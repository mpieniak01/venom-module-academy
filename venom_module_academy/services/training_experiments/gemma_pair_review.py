"""Metered three-arm reviews. Only anonymous conversations reach the judges."""

from hashlib import sha256
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Callable

from venom_module_academy.services.remote_training.lifecycle import atomic_json
from venom_module_academy.services.remote_training.paths import operator_path
from venom_module_academy.training.scripts.academy import (
    gemma_campaign_decision as decision,
    gemma_conversation_compare as compare,
    gemma_remote_review as reviewer,
    gemma_review_qualification as qualification,
)

from .retention import read_object

REVIEWS = ("review", "independent")


def policy(source: dict, cases: list[dict]) -> dict:
    other = reviewer.Reviewer.model_validate(source["independent_reviewer"])
    if (
        not all(other.model_dump().values())
        or other.model.casefold().split(":")[0]
        == reviewer.MODEL.casefold().split(":")[0]
    ):
        raise ValueError("campaign_gemma_reviewer_not_independent")
    families = {c["family_id"] for c in cases}
    sample = source["audit_families"]
    if not isinstance(sample, list) or not sample or not set(sample) <= families:
        raise ValueError("campaign_gemma_sample_invalid")
    return {
        "independent_reviewer": other.model_dump(),
        "independent_sha256": qualification.reviewer_sha256(other),
        "audit_families": sorted(set(sample)),
        "min_gain_families": decision.MIN_GAIN_FAMILIES,
        "max_losses": 0,
    }


def sample(packet: dict, comparison: dict, audit: list[str]) -> dict:
    """Keep whole families for gains, losses and critical errors on any arm."""
    selected = set(audit)
    for case, family in comparison["case_families"].items():
        grades = [
            qualification.grade(arm["cases"][case])
            for arm in comparison["arms"].values()
        ]
        if len({"0" in bits for bits, _, _ in grades}) > 1 or any(
            critical or unknown for _, critical, unknown in grades
        ):
            selected.add(family)
    return {
        "bundle_id": packet["bundle_id"],
        "cases": [c for c in packet["cases"] if c["family_id"] in selected],
    }


def _micro(cost: str) -> int:
    return int(
        (reviewer._money(cost) * 1_000_000).to_integral_value(rounding=ROUND_CEILING)
    )


def _packet(directory: Path, name: str) -> dict:
    return read_object(
        directory
        / "blind"
        / ("reviewer.json" if name == "review" else "independent.json")
    )


def run(
    intent: dict,
    directory: Path,
    rubric: Path,
    *,
    cache_root: Path,
    clock: Callable[[], float],
) -> dict:
    """Executor entry point for an authorized review, using the existing request ledger."""
    name = intent["name"]
    packet = _packet(directory, name)
    profile = reviewer.Reviewer.model_validate(intent["reviewer"])
    raw = operator_path(rubric).read_bytes()
    if (
        name not in REVIEWS
        or compare.fingerprint(packet) != intent["packet_sha256"]
        or qualification.reviewer_sha256(profile) != intent["reviewer_sha256"]
        or sha256(raw).hexdigest() != intent["rubric_sha256"]
    ):
        raise ValueError("campaign_gemma_review_changed")
    target = directory / name
    budget = min(
        Decimal(intent["max_cost_microusd"]) / 1_000_000,
        Decimal(str(reviewer.runtime.SETTINGS.OPENROUTER_CONVERSATION_LIMIT_USD)),
    )

    def before_request():
        if (directory / "stop.json").exists() or clock() >= intent["deadline_at"]:
            raise ValueError("campaign_gemma_review_interrupted")

    reviewer.run(
        packet,
        raw.decode().replace("\r\n", "\n").replace("\r", "\n"),
        target,
        budget,
        profile=profile,
        cache_root=cache_root,
        before_request=before_request,
    )
    return recover(intent, directory)


def recover(intent: dict, directory: Path) -> dict:
    """Read-only reconciliation after a lost reply. Never issue another request."""
    name = intent["name"]
    target = directory / name
    submission = read_object(target / "review.json")
    return {
        "operation_id": intent["operation_id"],
        "resource_id": name,
        "cost_microusd": _micro(read_object(target / "progress.json")["usd"]),
        "review_sha256": compare.fingerprint(submission),
    }


def bind(
    directory: Path, state: dict, name: str, rubric: Path, *, independent=None
) -> dict:
    packet = _packet(directory, name)
    intent = state["intents"][name]
    receipt = state["receipts"][name]
    profile = reviewer.Reviewer.model_validate(intent["reviewer"])
    key = read_object(directory / "blind/key.json")
    key["mapping"] = {
        case["id"]: key["mapping"][case["id"]] for case in packet["cases"]
    }
    proof = qualification.bind_review(
        packet,
        rubric,
        directory / name,
        blind_key=key,
        independent_review=independent,
        profile=profile,
    )
    expected = state["plan"][
        "reviewer_sha256" if name == "review" else "independent_sha256"
    ]
    if (
        compare.fingerprint(packet) != intent["packet_sha256"]
        or proof["reviewer_sha256"] != expected
        or proof["rubric_sha256"] != state["plan"]["rubric_sha256"]
        or proof["review_sha256"] != receipt["review_sha256"]
        or _micro(proof["cost_usd"]) != receipt["cost_microusd"]
    ):
        raise ValueError("campaign_gemma_review_mismatch")
    return proof


def prepare(
    directory: Path, state: dict, name: str, comparison: dict | None = None
) -> dict:
    plan = state["plan"]
    profile = reviewer.PRIMARY
    packet = _packet(directory, "review")
    if name == "independent":
        if comparison is None:
            raise ValueError("campaign_gemma_comparison_missing")
        profile = reviewer.Reviewer.model_validate(plan["independent_reviewer"])
        packet = sample(packet, comparison, plan["audit_families"])
        atomic_json(directory / "blind/independent.json", packet)
    return {
        "reviewer": profile.model_dump(),
        "reviewer_sha256": qualification.reviewer_sha256(profile),
        "packet_sha256": compare.fingerprint(packet),
        "rubric_sha256": plan["rubric_sha256"],
    }


def evaluate(
    directory: Path, state: dict, comparison: dict, rubric: Path, registered: dict
) -> dict:
    primary = _packet(directory, "review")
    packet = _packet(directory, "independent")
    if packet != sample(primary, comparison, state["plan"]["audit_families"]):
        raise ValueError("campaign_gemma_sample_changed")
    second = bind(directory, state, "independent", rubric)
    hidden = second["unblinding"]
    arms = {arm: {} for arm in comparison["arms"]}
    for row in hidden["review"]["grades"]:
        case = row["id"]
        for label, grade in zip(
            hidden["key"]["mapping"][case], row["grades"], strict=True
        ):
            arms[label][case] = grade
    independent = {
        "bundle_id": second["bundle_id"],
        "reviewer_id": second["reviewer_sha256"],
        "arms": arms,
        "review_sha256": second["review_sha256"],
        "cost_usd": second["cost_usd"],
    }
    proof = bind(directory, state, "review", rubric, independent=independent)
    result = decision.decide(
        comparison,
        "candidate",
        {**registered, "campaign_review": proof},
        control="control",
    )
    result["review_cost_usd"] = str(
        Decimal(proof["cost_usd"]) + Decimal(second["cost_usd"])
    )
    result["review_costs_usd"] = {
        "review": proof["cost_usd"],
        "independent": second["cost_usd"],
    }
    result["audit_families"] = sorted({c["family_id"] for c in packet["cases"]})
    atomic_json(directory / "independent-proof.json", second)
    atomic_json(directory / "campaign-review.json", proof)
    return result
