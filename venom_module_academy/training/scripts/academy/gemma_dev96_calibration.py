"""Prepare a blind DEV96 calibration and verify completed review receipts offline."""

from __future__ import annotations

import argparse
import hashlib
import json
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

from . import gemma_competence as competence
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


def arbitration_packet(packet, jobs, differences, rubric):
    """Expose only unresolved turns, without labels, verdicts or future context."""
    cases = {case["id"]: case for case in packet["cases"]}
    disputed = {(row["case"], row["variant"], row["turn"]) for row in differences}
    items = []
    for job in jobs:
        case = cases[job["case"]]
        for variant in job["variants"]:
            answers = case["answers"][variant - 1]
            for turn, answer in enumerate(answers, 1):
                key = (case["id"], variant, turn)
                if job["status"] in {"agrees", "disagrees"} and key not in disputed:
                    continue
                rules = case["criteria"][turn - 1] if "criteria" in case else []
                checks = [
                    {
                        "skill": rule["skill"],
                        "matched": competence.matches(answer["text"], rule),
                    }
                    for rule in rules
                ]
                item = {
                    "turn": turn,
                    "turns": case["turns"][:turn],
                    "answers": answers[:turn],
                    "criteria": rules,
                }
                identifier = reviewer.digest(
                    [case["id"], job["request_sha256"], variant, item]
                )
                items.append({"id": identifier, **item})
                job.setdefault("checks", []).append(
                    {
                        "id": identifier,
                        "variant": variant,
                        "turn": turn,
                        "signals": checks,
                    }
                )
    return {"rubric": rubric, "items": items}


def reconcile(packet, decisions):
    """Record a separate source review. It cannot certify the primary reviewer."""
    if decisions.get("packet_sha256") != reviewer.digest(packet):
        raise ValueError("arbitration_packet_changed")
    pending = {item["id"]: item for item in packet["items"]}
    resolved = []
    for decision in decisions["decisions"]:
        item = pending.pop(decision["id"], None)
        grade = reviewer.TurnGrade.model_validate(decision["grade"])
        if item is None or grade.turn != item["turn"] or not grade.reason.strip():
            raise ValueError("invalid_arbitration_decision")
        answer = item["answers"][-1]
        isolated = reviewer.ConversationGrade(
            turns=[grade.model_copy(update={"turn": 1})]
        )
        reviewer.isolated_grades(
            {"id": item["id"], "answers": [[answer]]}, isolated.model_dump_json()
        )
        if grade.verdict == "pass" and any(
            ("sentence" in rule or "exact" in rule)
            and not competence.matches(answer["text"], rule)
            for rule in item["criteria"]
        ):
            raise ValueError("arbitration_literal_violation")
        resolved.append(decision)
    return {
        "resolved": resolved,
        "pending": sorted(pending),
        "promotion_allowed": False,
    }


def replay(pack: Path, cards: Path, prepared: Path, archives: list[Path]) -> dict:
    """Compare exact archived requests with the frozen reference without a client."""
    summary = prepare(pack, cards, prepared)
    rubric = operator_path(pack / "rubric.md").read_text(encoding="utf-8")
    packet = compare.read(prepared / "reviewer.json")
    reference = compare.read(prepared / "reference.json")
    archives = list(dict.fromkeys(operator_path(path) for path in archives))
    if not archives or any(not path.is_dir() for path in archives):
        raise ValueError("review_archive_directory_required")

    jobs = []
    differences = []
    totals = Counter()
    for case, expected in zip(packet["cases"], reference["grades"], strict=True):
        offset = 0
        for request_case in reviewer.review_cases([case], rubric):
            payload = reviewer.request(request_case, rubric)
            token = reviewer.digest(payload)
            cap = reviewer.reserve(payload)
            count = len(request_case["answers"])
            target = expected["grades"][offset : offset + count]
            job = {
                "case": case["id"],
                "variants": list(range(offset + 1, offset + count + 1)),
                "request_sha256": token,
                "sources": [],
                "invalid_sources": [],
            }
            jobs.append(job)
            signatures = set()
            for directory in archives:
                row = None
                path = directory / f"{token}.json"
                try:
                    row = reviewer._read_optional(path)
                    if row is None:
                        continue
                    checked, _ = reviewer._checked_grade(request_case, row, cap)
                except (OSError, ValueError) as error:
                    job["invalid_sources"].append(
                        {
                            "path": str(path),
                            "reason": "finish_length"
                            if row and row.get("finish") == "length"
                            else type(error).__name__,
                        }
                    )
                    continue
                job["sources"].append(str(path))
                signatures.add(tuple(qualification.grade(g) for g in checked["grades"]))

            if len(signatures) != 1:
                if signatures:
                    job["status"] = "conflict"
                else:
                    job["status"] = "invalid" if job["invalid_sources"] else "missing"
                offset += count
                continue

            (signature,) = signatures
            actual = {
                "id": case["id"],
                "grades": [
                    {"pass": marks, "critical": critical}
                    for marks, critical, _ in signature
                ],
            }
            metrics = reviewer.concordance(
                [actual], [{"id": case["id"], "grades": target}]
            )
            totals.update(
                {k: v for k, v in metrics.items() if k != "promotion_allowed"}
            )
            job["status"] = (
                "agrees" if metrics["matched"] == metrics["turns"] else "disagrees"
            )
            for variant, actual_grade, expected_grade in zip(
                job["variants"], actual["grades"], target, strict=True
            ):
                for turn, (mark, wanted) in enumerate(
                    zip(actual_grade["pass"], expected_grade["pass"], strict=True), 1
                ):
                    observed = (mark, turn in actual_grade["critical"])
                    required = (wanted, turn in expected_grade["critical"])
                    if observed != required:
                        differences.append(
                            {
                                "case": case["id"],
                                "variant": variant,
                                "turn": turn,
                                "actual": observed,
                                "expected": required,
                            }
                        )
            offset += count
    arbitration = arbitration_packet(packet, jobs, differences, rubric)
    return {
        **summary,
        "arbitration": arbitration,
        "status": "archive_audit",
        "requests_by_status": dict(Counter(job["status"] for job in jobs)),
        "turn_agreement": dict(totals),
        "disagreements": differences,
        "requests": jobs,
        "new_cost_usd": "0",
        "promotion_allowed": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("cards", type=Path)
    parser.add_argument("prepared", type=Path)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--receipts", type=Path)
    inputs.add_argument("--audit-archive", type=Path, action="append")
    parser.add_argument("--qualification-output", type=Path)
    parser.add_argument("--arbitration-output", type=Path)
    parser.add_argument("--decisions", type=Path)
    args = parser.parse_args()
    if (args.arbitration_output or args.decisions) and not args.audit_archive:
        parser.error("arbitration requires --audit-archive")
    if bool(args.receipts) != bool(args.qualification_output):
        parser.error("--receipts and --qualification-output must be supplied together")
    if args.audit_archive:
        result = replay(args.pack, args.cards, args.prepared, args.audit_archive)
        packet = result.pop("arbitration")
        result["arbitration_sha256"] = reviewer.digest(packet)
        result["arbitration_turns"] = len(packet["items"])
        if args.arbitration_output:
            _pin(operator_path(args.arbitration_output), packet)
        if args.decisions:
            result["source_review"] = reconcile(packet, compare.read(args.decisions))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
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
