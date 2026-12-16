"""Prepare a blind DEV96 calibration and verify completed review receipts offline."""

from __future__ import annotations

import argparse
import hashlib
from collections import Counter
from decimal import Decimal
from pathlib import Path
from random import SystemRandom
from secrets import token_hex

from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.services.remote_training.paths import operator_path

from . import gemma_conversation_compare as compare
from . import gemma_dev96 as dev96
from . import gemma_remote_review as reviewer
from . import gemma_review_qualification as qualification

_VARIANTS = ("reference", "paraphrase", "fault")


def _calibration_inputs(pack: Path, cards_path: Path):
    cards = compare.read(cards_path)
    cases = [
        {
            **{key: card[key] for key in ("id", "family_id", "scope", "construction")},
            **reviewer.case_inputs(card),
        }
        for card in cards
    ]
    dev, dev_sha = compare.read_panel(pack / "dev.json")
    probe, probe_sha = compare.read_panel(pack / "nf4" / "dev.json")
    if (
        Counter(case["scope"] for case in cases)
        != Counter(dict.fromkeys(dev96.SCOPES, 2))
        or any(
            len({case[key].casefold() for case in cases}) != len(cases)
            for key in ("id", "family_id", "construction")
        )
        or not dev96.disjoint(cases, dev)
        or not dev96.disjoint(cases, probe)
    ):
        raise ValueError("qualification_dev96_coverage_or_overlap")
    # Reproduce historical packets without criteria for receipt verification.
    # A new criteria-bearing panel must supply DEV96 rules for every turn.
    if any("criteria" in case for case in cases):
        if not all(isinstance(case.get("criteria"), list) for case in cases):
            raise ValueError("qualification_dev96_incomplete_criteria")
        dev96.validate(cases, probe=True)
    rubric = operator_path(pack / "rubric.md").read_bytes()
    target = {
        "panel_sha256": dev_sha,
        "rubric_sha256": hashlib.sha256(rubric).hexdigest(),
        "case_families": {case["id"]: case["family_id"] for case in (*dev, *probe)},
    }
    return cards, cases, rubric.decode(), target, probe_sha


def prepare(pack: Path, cards_path: Path, output: Path) -> dict:
    cards, cases, rubric, target, probe_sha = _calibration_inputs(pack, cards_path)
    output = operator_path(output)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    visible = {}
    anchor = {}
    for card in cards:
        answers = card["answers"]
        fault = card["fault"]
        marks, critical, _ = qualification.grade(fault)
        if (
            len(card["turns"]) != 3
            or len(marks) != 3
            or marks == "111"
            or set(answers) != set(_VARIANTS)
            or any(
                len(variant) != 3
                or not all(isinstance(t, str) and t.strip() for t in variant)
                for variant in answers.values()
            )
            or not fault["reason"].strip()
        ):
            raise ValueError("qualification_dev96_card_invalid")
        visible[card["id"]] = {
            label: [{"text": t, "truncated": False} for t in texts]
            for label, texts in answers.items()
        }
        anchor[card["id"]] = {
            "reference": {"pass": "111", "critical": []},
            "paraphrase": {"pass": "111", "critical": []},
            "fault": {"pass": marks, "critical": list(critical)},
        }
    with file_lock(output / ".calibration.lock"):
        _pin(output / "panel.json", cases)
        _, panel_sha = compare.read_panel(output / "panel.json")
        intent = compare._review_intent(
            panel_sha,
            target["rubric_sha256"],
            {
                label: compare.fingerprint(
                    {case: rows[label] for case, rows in visible.items()}
                )
                for label in _VARIANTS
            },
        )
        _pin(output / "intent.json", intent)
        key_path = output / "key.json"
        if key_path.exists():
            key = compare.read(key_path)
        else:
            random = SystemRandom()
            key = {
                "salt": token_hex(32),
                "mapping": {
                    case["id"]: random.sample(_VARIANTS, len(_VARIANTS))
                    for case in cases
                },
            }
            atomic_json(key_path, key)
        mapping = key["mapping"]
        if mapping.keys() != visible.keys() or any(
            sorted(labels) != sorted(_VARIANTS) for labels in mapping.values()
        ):
            raise ValueError("qualification_dev96_key_invalid")
        bundle = compare._bundle_id(intent, key)
        packet = {
            "bundle_id": bundle,
            "cases": [
                {
                    "id": case["id"],
                    "family_id": case["family_id"],
                    **reviewer.case_inputs(case),
                    "answers": [
                        visible[case["id"]][label] for label in mapping[case["id"]]
                    ],
                }
                for case in cases
            ],
        }
        reference = {
            "bundle_id": bundle,
            "grades": [
                {
                    "id": case["id"],
                    "grades": [
                        anchor[case["id"]][label] for label in mapping[case["id"]]
                    ],
                }
                for case in cases
            ],
        }
        _pin(output / "reviewer.json", packet)
        _pin(output / "reference.json", reference)
    return {
        "status": "awaiting_review_receipts",
        "cases_by_scope": dict(Counter(case["scope"] for case in cases)),
        "variants": len(cases) * len(_VARIANTS),
        "graded_turns": len(cases) * len(_VARIANTS) * 3,
        "rubric_sha256": target["rubric_sha256"],
        "reviewer_sha256": qualification.reviewer_sha256(),
        "calibration_panel_sha256": panel_sha,
        "dev_panel_sha256": target["panel_sha256"],
        "probe_panel_sha256": probe_sha,
        "reservation_usd": str(
            sum(
                (
                    reviewer.reserve(reviewer.request(case, rubric))
                    for case in reviewer.review_cases(packet["cases"], rubric)
                ),
                Decimal(0),
            )
        ),
    }


def _pin(path: Path, value) -> None:
    if path.exists():
        if compare.read(path) != value:
            raise ValueError("qualification_dev96_prepared_inputs_changed")
    else:
        atomic_json(path, value)


def register(
    pack: Path, cards: Path, prepared: Path, receipts: Path
) -> tuple[dict, dict]:
    summary = prepare(pack, cards, prepared)
    _, cases, _, target, _ = _calibration_inputs(pack, cards)
    proof = qualification.bind_review(
        compare.read(prepared / "reviewer.json"),
        pack / "rubric.md",
        receipts,
        blind_key=compare.read(prepared / "key.json"),
        blind_intent=compare.read(prepared / "intent.json"),
        panel_path=prepared / "panel.json",
    )
    caps = compare.read(pack / "nf4" / "campaign.json")["limits_microusd"]
    if Decimal(proof["cost_usd"]) > Decimal(caps["per_review"]) / reviewer.MILLION:
        raise ValueError("qualification_dev96_budget_exceeded")
    review = compare.read(receipts / "review.json")
    reference = compare.read(prepared / "reference.json")
    registered = qualification.register(
        {
            "panel_sha256": summary["calibration_panel_sha256"],
            "rubric_sha256": summary["rubric_sha256"],
            "reviewer_sha256": summary["reviewer_sha256"],
            "case_families": {case["id"]: case["family_id"] for case in cases},
            "reference": reference,
            "review": review,
            "review_proof": proof,
        }
    )
    assessment = qualification.verify(registered, target, exact_turns=True)
    return registered, {
        **summary,
        **assessment,
        "status": "qualified" if assessment["qualified"] else "disqualified",
        "observed_cost_usd": proof["cost_usd"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("cards", type=Path)
    parser.add_argument("prepared", type=Path)
    parser.add_argument("--receipts", type=Path)
    parser.add_argument("--qualification-output", type=Path)
    args = parser.parse_args()
    if bool(args.receipts) != bool(args.qualification_output):
        parser.error("--receipts and --qualification-output must be supplied together")
    if args.receipts is None:
        result = prepare(args.pack, args.cards, args.prepared)
    else:
        registered, result = register(
            args.pack, args.cards, args.prepared, args.receipts
        )
        if result["qualified"]:
            _pin(operator_path(args.qualification_output), registered)
    atomic_json(operator_path(args.prepared) / "report.json", result)


if __name__ == "__main__":
    main()
