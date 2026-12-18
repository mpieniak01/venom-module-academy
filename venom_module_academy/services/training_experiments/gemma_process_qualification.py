"""Offline DEV96 process qualification. Never issues a primary reviewer credential."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import gemma_dispute_evidence as evidence
from . import gemma_pair_review as review

r = review.reviewer
read = review.compare.read
grade = review.qualification.grade
SLOTS = ("a", "b", "c")


def mini_repair(case, row, payload):
    """Only settled truncation or a wrong turn index permits a linked replacement."""
    if (
        not isinstance(row, dict)
        or row.get("state") != "received"
        or not isinstance(row.get("id"), str)
        or not row["id"].strip()
        or row.get("provider") != r.ARCHIVE_MINI.provider
        or row.get("model") != r.ARCHIVE_MINI.model
        or r._money(row.get("cost")) > r.reserve(payload)
    ):
        return None
    if row.get("finish") == "stop":
        try:
            turns = r.ConversationGrade.model_validate_json(row["content"]).turns
        except (ValueError, TypeError, KeyError):
            return None
        if [t.turn for t in turns] == case.get(
            "review_turns", list(range(1, len(case["turns"]) + 1))
        ):
            return None
    elif row.get("finish") != "length":
        return None
    return dict(
        r.exact_turns(case, extended_mini=True), _repair_of=r.digest([payload, row])
    )


def _receive(case, rubric, profile, directory, trace):
    payload = r.request(case, rubric, profile=profile)
    token = r.digest(payload)
    row = r._read_optional(directory / (token + ".json"))
    trace[token] = (r.digest(row), row.get("id") if isinstance(row, dict) else None)
    if row is not None:
        try:
            record, _ = r._checked_grade(case, row, r.reserve(payload), profile=profile)
            return record["grades"][0]
        except r.IncompleteReview:
            if profile != r.PRIMARY:
                return None
        except (ValueError, KeyError, TypeError):
            return None
    elif profile != r.ARCHIVE_MINI:
        return None

    # Only a settled, count-deficient primary can be repaired. Keep its original
    # ID in the proof. New secondary jobs may use the strict schema directly.
    strict = r.request(r.exact_turns(case), rubric, profile=profile)
    key = r.digest(strict)
    replacement = r._read_optional(directory / (key + ".json"))
    # A preselected extended budget is distinct from a linked format repair.
    if replacement is None and profile == r.ARCHIVE_MINI:
        strict = r.request(
            r.exact_turns(case, extended_mini=True), rubric, profile=profile
        )
        key = r.digest(strict)
        replacement = r._read_optional(directory / (key + ".json"))
    if not isinstance(replacement, dict):
        return None
    if row is not None and replacement.get("id") == row["id"]:
        return None
    try:
        record, _ = r._checked_grade(
            case, replacement, r.reserve(strict), profile=profile
        )
    except (ValueError, KeyError, TypeError):
        repair = (
            mini_repair(case, replacement, strict)
            if profile == r.ARCHIVE_MINI
            else None
        )
        if not repair:
            return None
        trace.pop(token, None)
        trace[key] = (r.digest(replacement), replacement["id"])
        corrected = r.request(repair, rubric, profile=profile)
        key = r.digest(corrected)
        new = r._read_optional(directory / (key + ".json"))
        if not new or new.get("id") == replacement["id"]:
            return None
        try:
            record, _ = r._checked_grade(
                case, new, r.reserve(corrected), profile=profile
            )
        except (ValueError, KeyError, TypeError):
            return None
        replacement = new
    if row is None and token in trace:
        del trace[token]
    trace[key] = (r.digest(replacement), replacement["id"])
    return record["grades"][0]


def _validate_packet(folder, packet, panel, digest, rubric_hash):
    intent = read(folder / "intent.json")
    key = read(folder / "key.json")
    if (
        intent["panel_sha256"] != digest
        or intent["rubric_sha256"] != rubric_hash
        or review.compare._bundle_id(intent, key) != packet["bundle_id"]
    ):
        raise ValueError("process_bundle_changed")
    visible = {name: {} for name in ("fault", "reference", "paraphrase")}
    for case, original in zip(packet["cases"], panel, strict=True):
        cid = case["id"]
        if set(case) != {"id", "family_id", "turns", "criteria", "answers"} or any(
            case[k] != original[k] for k in ("id", "family_id", "turns", "criteria")
        ):
            raise ValueError("process_case_changed")
        labels = key["mapping"][cid]
        if sorted(labels) != sorted(visible):
            raise ValueError("process_mapping_changed")
        for label, answers in zip(labels, case["answers"], strict=True):
            visible[label][cid] = answers
    if {k: r.digest(v) for k, v in visible.items()} != intent["generation_seals"]:
        raise ValueError("process_answers_changed")
    return key["mapping"]


def _validate_reference(reference, packet, mapping):
    if reference["bundle_id"] != packet["bundle_id"]:
        raise ValueError("process_reference_changed")
    for row in reference["grades"]:
        for label, expected in zip(mapping[row["id"]], row["grades"], strict=True):
            marks, _, unknown = grade(expected)
            if unknown or (label == "fault") != ("0" in marks):
                raise ValueError("process_reference_changed")


def _route(packet, panel, panel_hash, rubric, receipts, trace):
    arms = {label: {"cases": {}} for label in SLOTS}
    families = {c["id"]: c["family_id"] for c in panel}
    missing = set()
    for case in packet["cases"]:
        cid = case["id"]
        for label, single in zip(SLOTS, r.review_cases([case], rubric), strict=True):
            row = _receive(single, rubric, r.PRIMARY, receipts, trace)
            if row is None:
                missing.add((cid, label))
                # Only a routing sentinel. Never score or credit an absent verdict.
                row = {"pass": "111", "critical": [], "unresolved": True}
            arms[label]["cases"][cid] = row
    audit = [
        min(
            (c["family_id"] for c in panel if c["scope"] == scope),
            key=lambda f: r.digest([panel_hash, f]),
        )
        for scope in sorted(review.dev96.SCOPES)
    ]
    selected, routing = review.route(
        packet,
        dict(arms=arms, case_families=families),
        audit,
        {cid: SLOTS for cid in families},
        selective=True,
    )
    return arms, missing, selected, routing


def _turns(row):
    marks, critical, unknown = grade(row)
    if unknown:
        raise ValueError("process_unknown_grade")
    return [(bit, i in critical) for i, bit in enumerate(marks, 1)]


def _second(selected, routing, rubric, directory, trace):
    answers = {}
    missing = 0
    for case in selected["cases"]:
        cid = case["id"]
        indices = routing["review_turns"][cid]
        for label, single in zip(SLOTS, r.review_cases([case], rubric), strict=True):
            row = _receive(single, rubric, r.ARCHIVE_MINI, directory, trace)
            if row is None:
                missing += 1
                continue
            for i, verdict in zip(indices, _turns(row), strict=True):
                answers[cid, label, i] = verdict
    return answers, missing


def _stub(selected, routing):
    second = {}
    abstained = set()
    for case in selected["cases"]:
        cid = case["id"]
        for label, answers in zip(SLOTS, case["answers"], strict=True):
            for i in routing["review_turns"][cid]:
                key = cid, label, i
                text = answers[i - 1]["text"]
                rules = case["criteria"][i - 1]
                checks = [review.competence.matches(text, rule) for rule in rules]
                if (
                    review.source_conflict(text, rules, case["turns"][:i])
                    or False in checks
                ):
                    second[key] = ("0", False)
                elif checks and all(checks):
                    second[key] = ("1", False)
                else:
                    abstained.add(key)
    return second, abstained


def adjudicate(
    packet, arms, missing, routing, second, *, votes=None, abstained=frozenset()
):
    primary = {
        (cid, label, i): turn
        for label, arm in arms.items()
        for cid, row in arm["cases"].items()
        if (cid, label) not in missing
        for i, turn in enumerate(_turns(row), 1)
    }
    decisions = evidence.resolve(
        packet, routing, primary, second, SLOTS, votes=votes, abstained=abstained
    )
    conflicts = review.reconcile_evidence({"status": "confirmation_required"}, routing)
    for conflict in conflicts.get("source_conflicts", []):
        decisions.pop(
            (conflict["case_id"], SLOTS[conflict["variant"] - 1], conflict["turn"]),
            None,
        )
    return decisions


def _score(
    reference, arms, missing, routing, second, decisions=None, *, abstained=frozenset()
):
    counts = Counter(
        correct=0,
        wrong=0,
        false_accept=0,
        false_reject=0,
        critical_mismatch=0,
        arbitrated=0,
        resolved_disagreements=0,
        evidence_holds=0,
        unresolved=0,
        primary_errors=0,
        flagged_errors=0,
        routed_errors=0,
        shared_critical_misses=0,
    )
    flagged = {
        (x["case_id"], SLOTS[x["variant"] - 1], x["turn"]) for x in routing["flags"]
    }
    conflicts = review.reconcile_evidence({"status": "confirmation_required"}, routing)
    blocked = {
        (x["case_id"], SLOTS[x["variant"] - 1], x["turn"])
        for x in conflicts.get("source_conflicts", [])
    }
    holds = {
        (x["case_id"], SLOTS[x["variant"] - 1], x["turn"])
        for x in routing.get("evidence_holds", [])
    }
    seen = set()
    for case in reference["grades"]:
        cid = case["id"]
        if cid in seen:
            raise ValueError("process_duplicate_reference")
        seen.add(cid)
        for label, expected in zip(SLOTS, case["grades"], strict=True):
            gold = _turns(expected)
            actual = (
                None if (cid, label) in missing else _turns(arms[label]["cases"][cid])
            )
            if len(gold) != 3 or (actual is not None and len(actual) != 3):
                raise ValueError("process_grade_length")
            for i, truth in enumerate(gold, 1):
                key = (cid, label, i)
                primary = actual[i - 1] if actual else None
                routed = i in routing["review_turns"].get(cid, [])
                other = second.get(key)
                counts["turns"] += 1
                counts["critical"] += truth[1]
                counts["positive"] += truth[0] == "1"
                counts["selected"] += routed
                counts["source_blocks"] += key in blocked
                counts["missing_primary"] += primary is None
                counts["missing_secondary"] += (
                    routed and other is None and key not in abstained
                )
                counts["disagreements"] += (
                    primary is not None and other is not None and primary != other
                )
                if primary is not None and primary != truth:
                    counts["primary_errors"] += 1
                    counts["flagged_errors"] += key in flagged
                    counts["routed_errors"] += routed
                    counts["shared_critical_misses"] += truth[1] and primary == other
                verdict = primary
                if (
                    primary is None
                    or key in blocked
                    or (routed and (primary != other or key in (decisions or {})))
                ):
                    finding = (decisions or {}).get(key)
                    if finding is None or primary is None or key in blocked:
                        counts["unresolved"] += 1
                        continue
                    verdict = finding.verdict
                    counts["arbitrated"] += 1
                    counts["resolved_disagreements"] += (
                        other is not None and primary != other
                    )
                elif decisions is not None and key in holds:
                    counts["evidence_holds"] += 1
                    counts["unresolved"] += 1
                    continue
                if verdict == truth:
                    counts["correct"] += 1
                else:
                    counts["wrong"] += 1
                    counts["false_accept"] += verdict[0] == "1" and truth[0] == "0"
                    counts["false_reject"] += verdict[0] == "0" and truth[0] == "1"
                    counts["critical_mismatch"] += verdict[1] != truth[1]
    if (
        seen != set(arms[SLOTS[0]]["cases"])
        or not 0 < counts["positive"] < counts["turns"]
        or not counts["critical"]
    ):
        raise ValueError("process_reference_incomplete")
    return counts


def _diagnose(packet, arms, missing, selected, routing, second, reference, counts):
    """Turn decisions are independent once routing is frozen. Verify the joint witness."""
    if missing:
        return dict(
            confirmed=counts["correct"], ceiling=None, missing_primary=len(missing)
        )
    witness = dict(second)
    gaps = []
    for case in selected["cases"]:
        cid = case["id"]
        for label in SLOTS:
            for index in routing["review_turns"][cid]:
                key = cid, label, index
                if key not in second:
                    gaps.append(key)

    def score(other):
        decisions = adjudicate(packet, arms, missing, routing, other)
        return _score(reference, arms, missing, routing, other, decisions)["correct"]

    # Routing is frozen. Compare all three verdicts per slot and verify the joint result.
    for key in gaps:
        witness[key] = ("1", False)
    best = score(witness)
    for key in gaps:
        for mark in (("0", False), ("0", True)):
            trial = {**witness, key: mark}
            candidate = score(trial)
            if candidate > best:
                best, witness = candidate, trial
    return dict(
        ceiling=best,
        confirmed=counts["correct"],
        missing_turns=len(gaps),
        blocked_turns=72 - best,
        joint_verified=score(witness) == best,
    )


def qualify(
    campaign, archives, *, blind=None, simulate_source=False, diagnostics=False
):
    """Use two or more independent archives. Older rubrics are diagnostic only."""
    policy = read(campaign / "campaign.json")
    if (
        policy.get("selective_review") is not True
        or policy["independent_reviewer"] != r.ARCHIVE_MINI.model_dump()
    ):
        raise ValueError("process_policy_changed")
    target = (campaign / "rubric.md").read_bytes()
    if not target.startswith(r.ISOLATED.encode()):
        raise ValueError("process_policy_changed")
    dev, dev_hash = review.compare.read_panel(campaign / "dev.json")
    probe, probe_hash = review.compare.read_panel(campaign / "nf4/dev.json")
    review.dev96.validate(dev)
    review.dev96.validate(probe, probe=True)
    seen = dev + probe
    if not review.dev96.disjoint(dev, probe):
        raise ValueError("process_overlap")
    reports = []
    receipt_ids = []
    for folder, rubric_path, primary, independent in archives:
        panel, digest = review.compare.read_panel(folder / "panel.json")
        review.dev96.validate(panel, probe=True)
        if not review.dev96.disjoint(seen, panel):
            raise ValueError("process_overlap")
        seen += panel
        raw = rubric_path.read_bytes()
        rubric = raw.decode()
        rubric_hash = sha256(raw).hexdigest()
        packet = read(folder / "reviewer.json")
        trace = {}
        arms, missing, selected, routing = _route(
            packet, panel, digest, rubric, primary, trace
        )
        second, absent = _second(selected, routing, target.decode(), independent, trace)
        abstained = set()
        if simulate_source:
            second, abstained = _stub(selected, routing)
        proof = (blind or {}).get(digest)
        votes = evidence.blind_votes(packet, rubric, proof)
        automatic = adjudicate(
            packet, arms, missing, routing, second, abstained=abstained
        )
        decisions = adjudicate(
            packet, arms, missing, routing, second, votes=votes, abstained=abstained
        )
        # Blind selection and both waves are complete before accessing the answer key.
        mapping = _validate_packet(folder, packet, panel, digest, rubric_hash)
        reference = read(folder / "reference.json")
        _validate_reference(reference, packet, mapping)
        before = _score(reference, arms, missing, routing, second, abstained=abstained)
        source = _score(
            reference, arms, missing, routing, second, automatic, abstained=abstained
        )
        counts = _score(
            reference, arms, missing, routing, second, decisions, abstained=abstained
        )
        if raw == target:
            receipt_ids.extend(item[1] for item in trace.values())
        reports.append(
            dict(
                **(
                    dict(
                        impact=_diagnose(
                            packet,
                            arms,
                            missing,
                            selected,
                            routing,
                            second,
                            reference,
                            counts,
                        )
                    )
                    if diagnostics
                    else {}
                ),
                panel_sha256=digest,
                rubric_sha256=rubric_hash,
                current=raw == target,
                before=dict(before),
                source_only=dict(source),
                metrics=dict(counts),
                stub_abstentions=len(abstained),
                blind_sha256=proof[2] if proof else None,
                resolutions=[
                    dict(
                        case=cid,
                        slot=label,
                        turn=i,
                        reason=x.reason,
                        verdict=x.verdict,
                        digest=x.digest,
                    )
                    for (cid, label, i), x in decisions.items()
                ],
                primary_missing_jobs=len(missing),
                secondary_missing_jobs=absent,
                secondary_jobs=3 * len(selected["cases"]),
                routing=routing,
                receipts_sha256=r.digest(trace),
                reference_sha256=r.digest(reference),
                passed=counts["correct"] == counts["turns"] == 72,
            )
        )
    current = [x for x in reports if x["current"]]
    return dict(
        schema="dev96_process_v3",
        simulated=simulate_source,
        panels=reports,
        campaign_sha256=sha256((campaign / "campaign.json").read_bytes()).hexdigest(),
        rubric_sha256=sha256(target).hexdigest(),
        dev_sha256=dev_hash,
        probe_sha256=probe_hash,
        reviewer_ids=[
            review.qualification.reviewer_sha256(p) for p in (r.PRIMARY, r.ARCHIVE_MINI)
        ],
        process_qualified=not simulate_source
        and not blind
        and len(current) >= 2
        and all(x["passed"] for x in current),
        provider_receipts=all(
            isinstance(i, str) and i.startswith("gen-") and len(i) > 4
            for i in receipt_ids
        )
        and len(set(receipt_ids)) == len(receipt_ids),
        promotion_allowed=False,
        spent_usd=0,
    )


def campaign_proof(root):
    """Replay local evidence. Never trust a submitted qualification flag."""
    source = read(root / "campaign.json")
    rows = source["process_archives"]
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("process_archives_invalid")
    archives = []
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) != 4
            or not all(
                isinstance(x, str) and x and not Path(x).is_absolute() for x in row
            )
        ):
            raise ValueError("process_archives_invalid")
        paths = tuple((root / x).resolve() for x in row)
        if not all(x.is_relative_to(root.resolve()) for x in paths):
            raise ValueError("process_archives_invalid")
        archives.append(paths)
    report = qualify(root, archives)
    current = [p for p in report["panels"] if p["current"]]
    if (
        not report["process_qualified"]
        or not report["provider_receipts"]
        or any(
            p["primary_missing_jobs"]
            or p["secondary_missing_jobs"]
            or p["metrics"]["disagreements"] != p["metrics"]["resolved_disagreements"]
            for p in current
        )
    ):
        # Only complete, automatically resolved pairs can reach runtime.
        raise ValueError("campaign_gemma_process_unqualified")
    return dict(
        schema=report["schema"],
        report_sha256=r.digest(report),
        panel_sha256=report["dev_sha256"],
        rubric_sha256=report["rubric_sha256"],
        reviewer_ids=report["reviewer_ids"],
        panels=len(current),
        turns=sum(p["metrics"]["correct"] for p in current),
    )


def verify_campaign(root, pin, comparison, proof):
    replay = campaign_proof(root)
    if (
        r.digest(replay) != pin
        or any(
            replay[k] != comparison.get(k) for k in ("panel_sha256", "rubric_sha256")
        )
        or proof.get("independent_review", {}).get("reviewer_id")
        != replay["reviewer_ids"][1]
    ):
        raise ValueError("campaign_gemma_process_changed")
    return dict(qualified=True, reasons=[], process=replay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument(
        "--archive",
        nargs=4,
        action="append",
        type=Path,
        required=True,
        metavar=("PREPARED", "RUBRIC", "PRIMARY", "SECONDARY"),
    )
    parser.add_argument("--simulate-source", action="store_true")
    parser.add_argument(
        "--blind",
        nargs=4,
        action="append",
        default=[],
        metavar=("PANEL_SHA", "PACKET", "DECISIONS", "PIN"),
    )
    args = parser.parse_args()
    blind = {
        panel: (read(Path(packet)), read(Path(rows)), pin)
        for panel, packet, rows, pin in args.blind
    }
    panels = {
        review.compare.read_panel(folder / "panel.json")[1]
        for folder, *_ in args.archive
    }
    if len(blind) != len(args.blind) or blind.keys() - panels:
        parser.error("arbitration_panel_changed")
    print(
        json.dumps(
            qualify(
                args.campaign,
                args.archive,
                blind=blind,
                simulate_source=args.simulate_source,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
