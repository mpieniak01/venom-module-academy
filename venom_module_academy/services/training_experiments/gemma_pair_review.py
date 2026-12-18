"""Metered three-arm reviews. Only anonymous conversations reach the judges."""

import re
from collections import Counter
from hashlib import sha256
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Callable

from venom_module_academy.services.remote_training.lifecycle import atomic_json
from venom_module_academy.services.remote_training.paths import operator_path
from venom_module_academy.training.scripts.academy import (
    gemma_campaign_decision as decision,
    gemma_competence as competence,
    gemma_conversation_compare as compare,
    gemma_dev96 as dev96,
    gemma_remote_review as reviewer,
    gemma_review_qualification as qualification,
)

from .gemma_dispute_evidence import evidence_hold
from .retention import read_object

REVIEWS = ("review", "independent")


def policy(source: dict, cases: list[dict], rubric: str = "") -> dict:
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
    selective = source.get("selective_review", False)
    if type(selective) is not bool or (
        selective and not rubric.startswith(reviewer.ISOLATED)
    ):
        raise ValueError("campaign_gemma_selection_invalid")
    return {
        **({"selective_review": True} if selective else {}),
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


def source_conflict(text, rules, history):
    """Check empty answers, direct line constraints and source-backed codes."""
    if not text.strip():
        return True
    if (
        history
        and len(text.strip().splitlines()) > 1
        and re.search(
            r"(?:^|[.!?]\s+)(?:podaj|napisz|wpisz|zwróć|odpowiedz)\s+(?:tylko |wyłącznie )?(?:jeden wiersz|w jednym wierszu|w jednej linii|jedną linię|aktualny wiersz)\b",
            history[-1],
            re.I,
        )
    ):
        return True

    def identifiers(value):
        return {
            token.casefold() for token in re.findall(r"\b[A-Za-z]+-?[0-9]+\b", value)
        }

    supplied = identifiers("\n".join(history))
    present = identifiers(text)
    for rule in rules:
        alternatives = list(map(identifiers, rule.get("accept", [])))
        required = identifiers(" ".join(rule.get("require", [])))
        if alternatives:
            required |= set.intersection(*alternatives)
        if (required & supplied) - present:
            return True
    return False


def disputed_turns(
    answers: list, criteria: list, grade: dict | None, *, turns=None
) -> dict:
    """Select for review without consulting reference labels or changing a grade."""
    if not criteria or len(criteria) != len(answers):
        raise ValueError("campaign_gemma_criteria_missing")
    if grade is None:
        return {i: "missing" for i in range(1, len(answers) + 1)}
    marks, _, unresolved = qualification.grade(grade)
    flags = {}
    for i, (answer, rules, mark) in enumerate(
        zip(answers, criteria, marks, strict=True), 1
    ):
        if turns is not None and source_conflict(answer["text"], rules, turns[:i]):
            flags[i] = "source_missing"
        elif unresolved or answer.get("truncated"):
            flags[i] = "unresolved"
        elif mark == "0":
            flags[i] = "rejected"
        else:
            evidence = [competence.matches(answer["text"], rule) for rule in rules]
            if False in evidence:
                flags[i] = "contradiction"
            elif not evidence or None in evidence:
                flags[i] = "unconfirmed"
    return flags


def route(
    packet: dict, comparison: dict, audit: list, mapping: dict, *, selective=False
) -> tuple[dict, dict]:
    """Record blind positions locally. Keep the same anonymous turn sample across arms."""
    selected = {c["family_id"] for c in sample(packet, comparison, audit)["cases"]}
    flags = []
    holds = []
    for case in packet["cases"]:
        cid = case["id"]
        labels = mapping[cid]
        if (
            set(labels) != set(comparison["arms"])
            or len(labels) != len(comparison["arms"])
            or comparison["case_families"][cid] != case["family_id"]
        ):
            raise ValueError("campaign_gemma_mapping_invalid")
        for slot, (label, answers) in enumerate(
            zip(labels, case["answers"], strict=True), 1
        ):
            grade = comparison["arms"][label]["cases"][cid]
            disputed = disputed_turns(
                answers,
                case["criteria"],
                grade,
                turns=case["turns"] if selective else None,
            )
            if grade is not None:
                marks, critical, unknown = qualification.grade(grade)
                for i, (bit, rules) in enumerate(
                    zip(marks, case["criteria"], strict=True), 1
                ):
                    history = case.get("turns", [])[:i]
                    reason = (
                        "unknown_grade"
                        if unknown or len(history) != i
                        else evidence_hold(
                            history, answers[:i], rules, (bit, i in critical)
                        )
                    )
                    if reason:
                        # A matching keyword can conceal a false completion.
                        # Retain stronger source conflicts and original turn numbers.
                        if selective and reason == "plan_reported_completed":
                            disputed.setdefault(i, reason)
                        holds.append(
                            dict(
                                case_id=cid,
                                variant=slot,
                                turn=i,
                                reason=reason,
                                digest=reviewer.digest(
                                    [history, answers[:i], rules, bit, i in critical]
                                ),
                            )
                        )
            for turn, reason in disputed.items():
                flags.append(dict(case_id=cid, variant=slot, turn=turn, reason=reason))
                selected.add(case["family_id"])
    remaining = {c["family_id"] for c in packet["cases"]} - selected
    control = None
    disputed = {flag["case_id"] for flag in flags}
    clean_audit = set(audit) - {
        c["family_id"] for c in packet["cases"] if c["id"] in disputed
    }
    if selective and clean_audit:
        control = min(clean_audit)
    elif remaining:
        control = min(
            remaining,
            key=lambda family: compare.fingerprint([packet["bundle_id"], family]),
        )
        selected.add(control)
    cases = []
    routing = {"flags": flags, "control_family": control, "families": sorted(selected)}
    for case in packet["cases"]:
        family = case["family_id"]
        if family not in selected:
            continue
        if not selective or family in audit or family == control:
            cases.append(case)
            continue
        indices = sorted({f["turn"] for f in flags if f["case_id"] == case["id"]})
        if indices:
            end = indices[-1]
            subset = {
                key: case[key][:end]
                for key in ("turns", "criteria", "target_criteria")
                if key in case
            }
            cases.append(
                {
                    **subset,
                    "id": case["id"],
                    "family_id": family,
                    "answers": [a[:end] for a in case["answers"]],
                    "review_turns": indices,
                }
            )
    if holds:
        routing["evidence_holds"] = holds
    if selective:
        routing["review_turns"] = {
            c["id"]: c.get("review_turns", list(range(1, len(c["turns"]) + 1)))
            for c in cases
        }
    result = {"bundle_id": packet["bundle_id"], "cases": cases}
    if selective:
        result["selective_review"] = True
    return result, routing


def _selection(directory, plan, packet, comparison):
    if plan.get("competence", {}).get("target") != dev96.TARGET:
        return sample(packet, comparison, plan["audit_families"]), None
    return route(
        packet,
        comparison,
        plan["audit_families"],
        read_object(directory / "blind/key.json")["mapping"],
        selective=plan.get("selective_review", False),
    )


def _micro(cost: str) -> int:
    return int(
        (reviewer._money(cost) * 1_000_000).to_integral_value(rounding=ROUND_CEILING)
    )


def allocate_budget(plan, source):
    """Pin one lease ceiling before offer search. Keep both review windows intact."""
    if "review_reserves_microusd" not in source:
        return
    reserves = source["review_reserves_microusd"]
    policy = plan.get("vast")
    skills = plan.get("competence", {})
    if (
        not isinstance(policy, dict)
        or skills.get("target") != dev96.TARGET
        or plan.get("lease_scope") != "campaign_v1"
        or not isinstance(reserves, dict)
        or reserves.keys() != set(REVIEWS)
        or any(
            type(n) is not int or n < policy["review_microusd"]
            for n in reserves.values()
        )
    ):
        raise ValueError("campaign_gemma_review_reserves_invalid")
    total = min(plan["request"]["max_cost_microusd"], skills["max_microusd"])
    lease = min(policy["max_cost_microusd"], total - sum(reserves.values()))
    if lease <= 0:
        raise ValueError("campaign_gemma_review_reserves_invalid")
    plan["vast"] = dict(policy, max_cost_microusd=lease)
    plan["review_pool"] = dict(
        total_microusd=total, lease_microusd=lease, reserves=dict(reserves)
    )


def reference_message_budget(cases, rubric):
    """Estimate per-message holds on frozen DEV96 answers. Live payloads are checked again."""
    samples = [
        dict(
            case,
            answers=[
                [dict(text=t + " " * i, truncated=False) for t in case["expected"]]
                for i in range(3)
            ],
        )
        for case in cases
    ]
    return {
        name: max(
            _micro(str(reviewer.reserve(reviewer.request(c, rubric, profile=profile))))
            for single in reviewer.review_cases(samples, rubric)
            for c in (
                [
                    single,
                    dict(single, review_turns=list(range(1, len(single["turns"]) + 1))),
                ]
                if profile == reviewer.ARCHIVE_MINI
                and rubric.startswith(reviewer.ISOLATED)
                else [single]
            )
        )
        for name, profile in zip(
            REVIEWS, (reviewer.PRIMARY, reviewer.ARCHIVE_MINI), strict=True
        )
    }


def provider_limits(plan, *, settings=None, daily_used_usd=0, message_microusd=1):
    """Report configured ceilings separately from unobserved live key usage."""
    pool = plan.get("review_pool")
    if not pool:
        return {}
    settings = settings or reviewer.runtime.SETTINGS
    reserves = pool["reserves"]
    required = dict(
        message=max(
            message_microusd,
            max(plan.get("reference_message_microusd", {}).values(), default=1),
        ),
        conversation=max(reserves.values()),
        daily=sum(reserves.values()) + _micro(str(daily_used_usd)),
    )
    available = {
        name: int(
            reviewer._money(getattr(settings, f"OPENROUTER_{name.upper()}_LIMIT_USD"))
            * 1_000_000
        )
        for name in required
    }
    return dict(
        required_microusd=required,
        configured_microusd=available,
        blockers=[name for name in required if required[name] > available[name]],
    )


def check_provider_limits(plan):
    if provider_limits(plan).get("blockers"):
        raise ValueError("campaign_gemma_review_provider_limit")


def review_limit(state, name, remaining):
    plan = state["plan"]
    pool = plan.get("review_pool")
    if not pool:
        return min(remaining, plan["vast"]["review_microusd"])
    lease = state["receipts"]["control"]
    if (
        state["cleanup"].get("state") != "released"
        or lease.get("released") is not True
        or lease["cost_microusd"] != pool["lease_microusd"]
    ):
        raise ValueError("campaign_gemma_review_lease_unconfirmed")
    # Keep the entire rental reservation even if preliminary billing is lower.
    prior = 0 if name == "review" else state["receipts"]["review"]["cost_microusd"]
    spent = max(state["cost_microusd"], pool["lease_microusd"] + prior)
    protected = pool["reserves"]["independent"] if name == "review" else 0
    limit = min(remaining, pool["total_microusd"] - spent - protected)
    if limit < pool["reserves"][name]:
        raise ValueError("campaign_gemma_review_pool_exhausted")
    return limit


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
        workers=intent.get("review_workers", 1),
    )
    return recover(intent, directory)


def reconcile_interrupted(intent, directory):
    """Account for dispatched requests without issuing or grading missing ones."""
    name = intent["name"]
    target = directory / name
    target.mkdir(mode=0o700, exist_ok=True)
    payer = reviewer.digest(str(target))
    total = Decimal(0)
    with reviewer.file_lock(target / "worker.lock"):
        for marker in target.glob("*.ledger"):
            row = reviewer._saved_reservation(
                target, marker.stem, payer, legacy_pending=False
            )
            if row is None and read_object(marker).get("phase") == "preparing":
                continue
            if not row or row.get("state") != "received" or not row.get("id"):
                return None
            total += reviewer._money(row["cost"])
    return dict(
        operation_id=intent["operation_id"],
        resource_id=name,
        cost_microusd=_micro(str(total)),
    )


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
        packet, routing = _selection(directory, plan, packet, comparison)
        if routing is not None:
            atomic_json(directory / "blind/routing.json", routing)
        atomic_json(directory / "blind/independent.json", packet)
    return {
        **(
            {
                "review_workers": 4,
                **({"routing_version": 1} if name == "independent" else {}),
            }
            if plan.get("competence", {}).get("target") == dev96.TARGET
            else {}
        ),
        "reviewer": profile.model_dump(),
        "reviewer_sha256": qualification.reviewer_sha256(profile),
        "packet_sha256": compare.fingerprint(packet),
        "rubric_sha256": plan["rubric_sha256"],
    }


def reconcile_evidence(result, routing):
    """An unsupported verdict cannot confirm a gain or establish a regression."""
    conflicts = [
        flag
        for flag in routing["flags"]
        if flag["reason"] in ("contradiction", "source_missing")
    ]
    result["routing"] = routing
    if routing.get("evidence_holds") and result["status"] in (
        "confirmation_required",
        "regression",
        "no_improvement",
    ):
        result.update(
            status="unresolved",
            next_step="keep_parent",
            reasons=["independent_evidence_required"],
        )
    if conflicts:
        result["source_conflicts"] = conflicts
        if result["status"] == "confirmation_required":
            result.update(
                status="unresolved",
                next_step="keep_parent",
                reasons=["source_review_required"],
            )
    return result


def _review_pair(item, mapping, comparison, independent):
    cid, turn = item["case_id"], item["turn"]
    arm = mapping[cid][item["variant"] - 1]
    first = comparison["arms"][arm]["cases"].get(cid)
    other = independent["arms"].get(arm, {}).get(cid)
    if first is None or other is None:
        return "missing"
    bits, critical, unknown = qualification.grade(first)
    marks, flagged, uncertain = qualification.grade(other)
    indices = independent.get("review_turns", {}).get(
        cid, list(range(1, len(bits) + 1))
    )
    if turn not in indices or len(indices) != len(marks):
        return "missing"
    if unknown or uncertain:
        return "uncertain"
    pos = indices.index(turn)
    if bits[turn - 1] != marks[pos] or (turn in critical) != (pos + 1 in flagged):
        return "disagreement"
    return "shared_rejection" if marks[pos] == "0" else "shared_acceptance"


def _snapshot(result):
    return {key: result[key] for key in ("status", "next_step", "reasons")}


def dispute_report(packet, routing, mapping, comparison, independent):
    """Replay only the selected evidence in blind order. Preserve signed grades."""
    from .gemma_process_qualification import SLOTS, adjudicate

    arms = {slot: {"cases": {}} for slot in SLOTS}
    missing = set()
    second = {}
    disputes = set()
    incomplete = False
    for case in packet["cases"]:
        cid = case["id"]
        indices = routing["review_turns"].get(cid, [])
        for slot, label in zip(SLOTS, mapping[cid], strict=True):
            grade = comparison["arms"][label]["cases"][cid]
            arms[slot]["cases"][cid] = grade
            if grade is None or qualification.grade(grade)[2]:
                missing.add((cid, slot))
                continue
            if not indices:
                continue
            other = independent["arms"][label].get(cid)
            if other is None:
                incomplete = True
                continue
            marks, critical, unknown = qualification.grade(other)
            if unknown:
                incomplete = True
                continue
            first, flags, _ = qualification.grade(grade)
            for pos, (i, bit) in enumerate(zip(indices, marks, strict=True), 1):
                key = cid, slot, i
                second[key] = (bit, pos in critical)
                if second[key] != (first[i - 1], i in flags):
                    disputes.add(key)
    findings = adjudicate(packet, arms, missing, routing, second)
    return dict(
        incomplete=incomplete or bool(missing),
        disputed_cases=sorted({cid for cid, _, _ in disputes}),
        disputed=len(disputes),
        supported=len(disputes & findings.keys()),
        pending=len(disputes - findings.keys()),
        shared_critical=sum(
            findings[key].verdict == ("0", True) for key in findings.keys() - disputes
        ),
        findings=[
            dict(
                case_id=cid,
                variant=SLOTS.index(slot) + 1,
                turn=i,
                reason=x.reason,
                verdict=list(x.verdict),
                evidence_sha256=x.digest,
            )
            for (cid, slot, i), x in findings.items()
        ],
        routing_sha256=compare.fingerprint(routing),
        overrides=0,
    )


def scored_arms(comparison, result):
    """Project only locally computed findings onto copies of the signed marks."""
    applied = result.get("arbitration", {}).get("applied", [])
    if not applied:
        return comparison["arms"]
    from copy import deepcopy

    arms = deepcopy(comparison["arms"])
    for item in applied:
        grade = arms[item["arm"]]["cases"][item["case_id"]]
        bit, critical = item["verdict"]
        turn = item["turn"]
        bits, flags, _ = qualification.grade(grade)
        grade["pass"] = bits[: turn - 1] + bit + bits[turn:]
        grade["critical"] = sorted(
            (set(flags) - {turn}) | ({turn} if critical else set())
        )
        qualification.grade(grade)
    for arm in arms.values():
        arm.update(compare._summary(arm["cases"]))
    return arms


def apply_findings(result, comparison, routing, mapping):
    """Run after proof verification. No operator-provided verdicts are read."""
    report = result["arbitration"]
    if (
        report["incomplete"]
        or report["pending"]
        or not report["findings"]
        or not result.get("independent_review")
        or result["independent_review"]["disagreements"] != report["disputed_cases"]
        or not (result.get("qualification") or {}).get("qualified")
        or (
            result["status"] == "unresolved"
            and result["reasons"] != ["decision_review_disagreement"]
        )
    ):
        return routing
    resolved = set()
    report["before"] = _snapshot(result)
    report["applied"] = []
    for finding in report["findings"]:
        cid, variant, turn = (finding[k] for k in ("case_id", "variant", "turn"))
        label = mapping[cid][variant - 1]
        grade = comparison["arms"][label]["cases"][cid]
        bits, flags, _ = qualification.grade(grade)
        report["overrides"] += finding["verdict"] != [bits[turn - 1], turn in flags]
        report["applied"].append(dict(finding, arm=label))
        resolved.add((cid, variant, turn))
    arms = scored_arms(comparison, result)
    report["scored_arms_sha256"] = compare.fingerprint(arms)
    effective = dict(
        comparison,
        arms=arms,
        deltas={
            ref: {"candidate": compare._delta(arms[ref], arms["candidate"])}
            for ref in ("base", "control")
        },
    )
    for ref, key in (("base", "quality"), ("control", "control_quality")):
        result[key], _ = decision._comparison(effective, "candidate", reference=ref)
    result.update(decision.score_quality(result))
    return dict(
        routing,
        evidence_holds=[
            h
            for h in routing.get("evidence_holds", [])
            if (h["case_id"], h["variant"], h["turn"]) not in resolved
        ],
    )


def record_impact(result, routing, mapping, comparison, independent):
    """Measure evidence gates only. Never change a review or authorize activation."""
    before = _snapshot(result)
    reconcile_evidence(result, routing)
    groups = {}
    for item in [
        *routing.get("evidence_holds", []),
        *result.get("source_conflicts", []),
    ]:
        key = item["case_id"], item["variant"], item["turn"]
        if key not in groups:
            groups[key] = _review_pair(item, mapping, comparison, independent)

    def retained(items):
        return [
            x
            for x in items
            if groups.get((x["case_id"], x["variant"], x["turn"])) != "shared_rejection"
        ]

    remaining = dict(
        routing,
        flags=retained(routing["flags"]),
        evidence_holds=retained(routing.get("evidence_holds", [])),
    )
    result["blocker_impact"] = dict(
        routing_sha256=compare.fingerprint(routing),
        affected_turns=len(groups),
        by_review_pair=dict(Counter(groups.values())),
        without_evidence_gates=before,
        without_shared_rejection_holds=_snapshot(
            reconcile_evidence(dict(before), remaining)
        ),
    )


def finalize_impact(result, policy, cost, elapsed, billing):
    """Replay the same competence and billing gates on diagnostic snapshots."""
    impact = result.get("blocker_impact")
    if impact is None:
        return
    impact["actual"] = _snapshot(result)
    for name in ("without_evidence_gates", "without_shared_rejection_holds"):
        alternative = dict(impact[name], competence=dict(result["competence"]))
        competence.conclude(alternative, policy, cost, elapsed, billing)
        impact[name] = dict(
            _snapshot(alternative),
            status_changed=alternative["status"] != result["status"],
            next_step_changed=alternative["next_step"] != result["next_step"],
        )


def evaluate(
    directory: Path, state: dict, comparison: dict, rubric: Path, registered: dict
) -> dict:
    primary = _packet(directory, "review")
    packet = _packet(directory, "independent")
    intent = state["intents"]["independent"]
    if "routing_version" not in intent and "review_workers" not in intent:
        expected = sample(primary, comparison, state["plan"]["audit_families"])
        routing = None
    elif intent.get("routing_version", 1) == 1:
        expected, routing = _selection(directory, state["plan"], primary, comparison)
    else:
        raise ValueError("campaign_gemma_sample_changed")
    if packet != expected or (
        routing is not None and read_object(directory / "blind/routing.json") != routing
    ):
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
    if routing and "review_turns" in routing:
        independent["review_turns"] = routing["review_turns"]
    proof = bind(directory, state, "review", rubric, independent=independent)
    result = decision.decide(
        comparison,
        "candidate",
        {**registered, "campaign_review": proof},
        control="control",
        exact_turns=state["plan"].get("competence", {}).get("target") == dev96.TARGET,
        **(
            {"process": (rubric.parent, state["plan"]["process_sha256"])}
            if "process_sha256" in state["plan"]
            else {}
        ),
    )
    result["review_cost_usd"] = str(
        Decimal(proof["cost_usd"]) + Decimal(second["cost_usd"])
    )
    result["review_costs_usd"] = {
        "review": proof["cost_usd"],
        "independent": second["cost_usd"],
    }
    if routing is not None:
        original_routing = routing
        mapping = read_object(directory / "blind/key.json")["mapping"]
        if "review_turns" in routing:
            report = dispute_report(primary, routing, mapping, comparison, independent)
            result["arbitration"] = report
            if "process_sha256" in state["plan"]:
                routing = apply_findings(result, comparison, routing, mapping)
        record_impact(
            result,
            routing,
            mapping,
            comparison,
            independent,
        )
        if "review_turns" in original_routing:
            if (
                report["shared_critical"]
                and not report.get("applied")
                and result["status"] != "unresolved"
            ):
                result.update(
                    status="unresolved",
                    next_step="keep_parent",
                    reasons=["critical_review_required"],
                )
        if routing is not original_routing:
            result["routing"] = original_routing
            result["blocker_impact"]["routing_sha256"] = compare.fingerprint(
                original_routing
            )
    result["audit_families"] = sorted({c["family_id"] for c in packet["cases"]})
    atomic_json(directory / "independent-proof.json", second)
    atomic_json(directory / "campaign-review.json", proof)
    return result
