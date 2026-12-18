"""Decide the next Gemma campaign stage from saved, blinded comparison evidence.

An offline reviewer qualification is registered from evidence containing
panel_sha256, rubric_sha256, reviewer_sha256, case_families, reference,
review and review_proof. The last two are blind submissions with bundle_id and grades.
Registration pins the evidence and recomputes conversation and critical
agreement. A reusable campaign_review binds the comparison's bundle,
saved reviewer identity and grade vectors to the private arm key. It
also records cost and may include independent_review. For a positive decision the latter
must contain bundle_id, reviewer_id and a common nonempty case sample
under arms, keyed by the two unblinded labels and then by case ID.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.services.remote_training.paths import operator_path
from venom_module_academy.training.scripts.academy import (
    gemma_conversation_compare as compare,
)
from venom_module_academy.training.scripts.academy import (
    gemma_review_qualification as review,
)

MIN_GAIN_FAMILIES = 2


def _arm(value: dict) -> tuple[dict, dict]:
    cases = value["cases"]
    if not isinstance(cases, dict) or not cases:
        raise ValueError("comparison_cases_missing")
    marks = {name: review.grade(grade) for name, grade in cases.items()}
    summary = compare._summary(cases)
    summary["passed"].sort()
    critical = summary["critical"]
    raw_critical = value.get("critical")
    if (
        not isinstance(raw_critical, dict)
        or raw_critical.keys() != critical.keys()
        or any(
            not isinstance(turns, list)
            or not all(type(turn) is int for turn in turns)
            or sorted(turns) != critical[case]
            for case, turns in raw_critical.items()
        )
        or any(
            value.get(key) != summary[key]
            for key in ("full", "turns", "first", "final")
        )
        or sorted(value["passed"]) != summary["passed"]
    ):
        raise ValueError("comparison_summary_differs")
    return marks, summary


def _comparison(
    comparison: dict, candidate: str, *, reference: str | None = None
) -> tuple[dict, dict]:
    parent = reference or comparison["base"]
    if (
        comparison.get("status") != "diagnostic_only"
        or comparison.get("activation_authorized") is not False
        or not isinstance(candidate, str)
        or candidate == parent
        or candidate not in comparison["adapter_bindings"]
    ):
        raise ValueError("comparison_candidate_unbound")

    a, left = _arm(comparison["arms"][parent])
    b, right = _arm(comparison["arms"][candidate])
    if a.keys() != b.keys() or any(len(a[key][0]) != len(b[key][0]) for key in a):
        raise ValueError("comparison_panel_differs")
    delta = compare._delta(
        {**left, "cases": comparison["arms"][parent]["cases"]},
        {**right, "cases": comparison["arms"][candidate]["cases"]},
    )
    if comparison["deltas"][parent][candidate] != delta:
        raise ValueError("comparison_delta_differs")
    families = comparison.get("case_families")
    if families is not None and (
        not isinstance(families, dict)
        or families.keys() != a.keys()
        or not all(compare.is_family_id(value) for value in families.values())
    ):
        raise ValueError("comparison_families_invalid")
    new_critical = {
        name: sorted(set(b[name][1]) - set(a[name][1]))
        for name in b
        if set(b[name][1]) - set(a[name][1])
    }
    return (
        {
            "conversations": len(a),
            "parent": left,
            "candidate": right,
            "delta": delta,
            "gained_families": (
                sorted({families[case] for case in delta["gains"]}) if families else []
            ),
            "lost_families": (
                sorted({families[case] for case in delta["losses"]}) if families else []
            ),
            "families_bound": families is not None,
            "new_critical": new_critical,
            "unresolved": {
                arm: sorted(
                    case for case, (_, _, unresolved) in marks.items() if unresolved
                )
                for arm, marks in ((parent, a), (candidate, b))
            },
        },
        {parent: a, candidate: b},
    )


def _campaign(qualification: object, comparison: dict) -> tuple[dict, str]:
    assert isinstance(qualification, dict)  # Bound by review.verify before this call.
    campaign = qualification.get("campaign_review")
    cost = review.check_review_proof(
        campaign,
        bundle_id=comparison.get("bundle_id"),
        review_sha256=comparison.get("review_sha256"),
        rubric_sha256=comparison.get("rubric_sha256"),
        case_families=comparison.get("case_families"),
    )
    review.verify_unblinding(campaign, comparison)
    return campaign, cost


def _secondary(
    campaign: dict, marks: dict, *, exact_turns: bool = False
) -> dict | None:
    secondary = campaign.get("independent_review")
    if secondary is None:
        return None
    if (
        not isinstance(secondary, dict)
        or secondary.get("bundle_id") != campaign["bundle_id"]
        or not isinstance(secondary.get("reviewer_id"), str)
        or not secondary["reviewer_id"].strip()
        or secondary["reviewer_id"] == campaign["reviewer_sha256"]
        or not isinstance(secondary.get("arms"), dict)
        or secondary["arms"].keys() != marks.keys()
    ):
        raise ValueError("independent_review_unbound")
    sample = None
    disagreements = set()
    for arm, rows in secondary["arms"].items():
        if not isinstance(rows, dict) or not rows or rows.keys() - marks[arm].keys():
            raise ValueError("independent_review_cases_invalid")
        if sample is None:
            sample = set(rows)
        elif rows.keys() != sample:
            raise ValueError("independent_review_cases_differ")
        for case, raw in rows.items():
            first, flagged, _ = marks[arm][case]
            second, critical, uncertain = review.grade(raw)
            if "review_turns" in secondary:
                selection = secondary["review_turns"]
                if (
                    not exact_turns
                    or not isinstance(selection, dict)
                    or selection.keys() != rows.keys()
                ):
                    raise ValueError("independent_review_selection_invalid")
                indices = selection[case]
                if (
                    not isinstance(indices, list)
                    or not indices
                    or any(
                        type(i) is not int or not 1 <= i <= len(first) for i in indices
                    )
                    or indices != sorted(set(indices))
                    or any(
                        bit == "0" and i not in indices
                        for i, bit in enumerate(first, 1)
                    )
                ):
                    raise ValueError("independent_review_selection_invalid")
                first = "".join(first[i - 1] for i in indices)
                flagged = tuple(
                    slot for slot, i in enumerate(indices, 1) if i in flagged
                )
            if len(first) != len(second):
                raise ValueError("independent_review_turns_differ")
            differs = (
                first != second if exact_turns else ("0" in first) != ("0" in second)
            )
            if uncertain or flagged != critical or differs:
                disagreements.add(case)
    return {"sample": sorted(sample or ()), "disagreements": sorted(disagreements)}


def _verdict(result: dict, status: str, *reasons: str) -> dict:
    return {
        **result,
        "status": status,
        "reasons": list(reasons),
        "next_step": "confirmation"
        if status == "confirmation_required"
        else "keep_parent",
    }


def decide(
    comparison: dict | None,
    candidate: str,
    qualification: dict | None = None,
    *,
    control: str | None = None,
    exact_turns: bool = False,
    process: tuple[Path, str] | None = None,
) -> dict:
    """Issue a fail-closed stage decision. It never authorizes activation."""
    result: dict[str, Any] = {
        "schema_version": 1,
        "reference": comparison.get("base") if isinstance(comparison, dict) else None,
        "candidate": candidate,
        "activation_authorized": False,
        "quality": None,
        "qualification": None,
        "independent_review": None,
        "review_cost_usd": None,
    }
    if not isinstance(comparison, dict):
        return _verdict(result, "unresolved", "comparison_missing")
    try:
        quality, marks = _comparison(comparison, candidate)
        if control is not None:
            if (
                control == comparison["base"]
                or control not in comparison["adapter_bindings"]
            ):
                raise ValueError("comparison_control_unbound")
            control_quality, control_marks = _comparison(
                comparison, candidate, reference=control
            )
            marks.update(control_marks)
            result["control_quality"] = control_quality
        result["comparison_sha256"] = compare.fingerprint(comparison)
        result["quality"] = quality
    except (KeyError, TypeError, ValueError, AttributeError):
        return _verdict(result, "unresolved", "comparison_malformed")

    if any(quality["unresolved"].values()) or (
        control is not None and any(control_quality["unresolved"].values())
    ):
        return _verdict(result, "unresolved", "conversation_review_unresolved")

    try:
        if process is not None:
            from venom_module_academy.services.training_experiments.gemma_process_qualification import (
                verify_campaign,
            )

            if not exact_turns or not isinstance(qualification, dict):
                raise ValueError("campaign_gemma_process_policy")
            assessment = verify_campaign(
                *process, comparison, qualification["campaign_review"]
            )
        else:
            assessment = review.verify(
                qualification, comparison, exact_turns=exact_turns
            )
        result["qualification"] = assessment
        if not assessment["qualified"]:
            return _verdict(result, "unresolved", *assessment["reasons"])
        campaign, result["review_cost_usd"] = _campaign(qualification, comparison)
        secondary = _secondary(campaign, marks, exact_turns=exact_turns)
        result["independent_review"] = secondary
    except OSError:
        return _verdict(result, "unresolved", "review_evidence_unreadable")
    except (KeyError, TypeError, ValueError) as exc:
        reason = (
            str(exc)
            if type(exc) is ValueError and str(exc).isidentifier()
            else "review_evidence_malformed"
        )
        return _verdict(result, "unresolved", reason)

    if secondary is not None and secondary["disagreements"]:
        return _verdict(result, "unresolved", "decision_review_disagreement")
    if control is not None and secondary is None:
        return _verdict(result, "unresolved", "independent_review_required")
    return score_quality(result)


def score_quality(result):
    """Apply the same quality gates after verified turn adjudication."""
    quality = result["quality"]
    control_quality = result.get("control_quality")
    secondary = result["independent_review"]
    regressions = []
    if quality["new_critical"]:
        regressions.append("new_critical_errors")
    if quality["delta"]["losses"]:
        regressions.append("parent_conversations_lost")
    if control_quality is not None:
        if control_quality["new_critical"]:
            regressions.append("new_critical_vs_control")
        if control_quality["delta"]["losses"]:
            regressions.append("control_conversations_lost")
    if regressions:
        return _verdict(result, "regression", *regressions)
    if quality["candidate"]["critical"]:
        return _verdict(result, "no_improvement", "critical_errors_remain")
    if len(quality["delta"]["gains"]) < MIN_GAIN_FAMILIES:
        return _verdict(result, "no_improvement", "insufficient_conversation_gain")
    if not quality["families_bound"]:
        return _verdict(result, "unresolved", "comparison_families_missing")
    if len(quality["gained_families"]) < MIN_GAIN_FAMILIES:
        return _verdict(result, "no_improvement", "insufficient_independent_families")
    if (
        control_quality is not None
        and len(control_quality["gained_families"]) < MIN_GAIN_FAMILIES
    ):
        return _verdict(result, "no_improvement", "insufficient_gain_vs_control")
    if secondary is None:
        return _verdict(result, "unresolved", "independent_review_required")
    return _verdict(result, "confirmation_required", "recovered_independent_families")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--comparison", type=Path)
    source.add_argument("--register-qualification", type=Path)
    source.add_argument(
        "--bind-review", type=Path, help="directory with the saved review receipts"
    )
    parser.add_argument("--packet", type=Path, help="original blinded review packet")
    parser.add_argument("--rubric", type=Path, help="original review rubric")
    parser.add_argument("--independent-review", type=Path)
    parser.add_argument(
        "--blind-key", type=Path, help="private arm mapping for the original packet"
    )
    parser.add_argument(
        "--blind-manifest",
        type=Path,
        help="original blinded packet manifest for qualification",
    )
    parser.add_argument("--panel", type=Path, help="original panel for qualification")
    parser.add_argument("--candidate")
    parser.add_argument("--qualification", type=Path)
    parser.add_argument("--campaign-review", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.bind_review:
            if not args.packet or not args.rubric:
                raise ValueError("review_binding_requires_packet_and_rubric")
            if args.candidate or args.qualification or args.campaign_review:
                raise ValueError("review_binding_takes_only_saved_review_evidence")
            result = review.bind_review(
                compare.read(args.packet),
                args.rubric,
                args.bind_review,
                blind_key=compare.read(args.blind_key) if args.blind_key else None,
                blind_intent=compare.read(args.blind_manifest)
                if args.blind_manifest
                else None,
                panel_path=args.panel,
                independent_review=compare.read(args.independent_review)
                if args.independent_review
                else None,
            )
        elif (
            args.packet
            or args.rubric
            or args.independent_review
            or args.blind_key
            or args.blind_manifest
            or args.panel
        ):
            raise ValueError("review_inputs_require_binding")
        elif args.register_qualification:
            if args.candidate or args.qualification or args.campaign_review:
                raise ValueError("registration_takes_only_saved_calibration_evidence")
            result = review.register(compare.read(args.register_qualification))
        else:
            if not args.candidate or (args.campaign_review and not args.qualification):
                raise ValueError("decision_requires_candidate_and_bound_qualification")
            qualification = (
                compare.read(args.qualification) if args.qualification else None
            )
            if args.campaign_review:
                if (
                    not isinstance(qualification, dict)
                    or "campaign_review" in qualification
                ):
                    raise ValueError("campaign_review_collision")
                qualification = {
                    **qualification,
                    "campaign_review": compare.read(args.campaign_review),
                }
            result = decide(
                compare.read(args.comparison), args.candidate, qualification
            )
        if args.output:
            output = operator_path(args.output)
            with file_lock(output.with_suffix(output.suffix + ".lock")):
                if output.exists():
                    if compare.read(output) != result:
                        raise ValueError("saved_decision_differs")
                else:
                    atomic_json(output, result)
        print(json.dumps(result, ensure_ascii=False))
    except (AttributeError, OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
