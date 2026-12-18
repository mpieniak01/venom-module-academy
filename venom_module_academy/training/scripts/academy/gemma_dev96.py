"""Shared, offline DEV96 gate for a Polish Gemma control/candidate pair."""

from collections import Counter, defaultdict

from . import gemma_competence as competence

TARGET = "dev96"
PROBE_DECISION = "competence_dev96_v1"
SCOPES = {
    "correction": {"correction"},
    "retention": {"retention"},
    "inflection": {"grammar", "vocative", "place", "name"},
    "fidelity": {"literal", "role", "message"},
}
SCOPE_BY_SKILL = {skill: scope for scope, skills in SCOPES.items() for skill in skills}


def validate(cases, *, probe=False):
    per_scope = 2 if probe else 8
    if (
        len(cases) != per_scope * len(SCOPES)
        or len({c["family_id"].casefold() for c in cases}) != len(cases)
        or len({c["construction"].casefold() for c in cases}) != len(cases)
        or Counter(c["scope"] for c in cases)
        != Counter({scope: per_scope for scope in SCOPES})
    ):
        raise ValueError("invalid_dev96_coverage")
    for case in cases:
        rules = case["criteria"]
        if (
            len(case["turns"]) != 3
            or len(rules) != 3
            or not all(
                turn
                and len({r["skill"] for r in turn}) == len(turn)
                and all(r.get("input_ok") is True for r in turn)
                for turn in rules
            )
            or any(
                not (SCOPES[case["scope"]] & {r["skill"] for r in rules[i]})
                for i in (1, 2)
            )
        ):
            raise ValueError("invalid_dev96_turns")
        for rule in (rule for turn in rules for rule in turn):
            competence.matches("", rule)


def disjoint(left, right):
    def signatures(cases):
        return (
            {c["family_id"].casefold() for c in cases},
            {c["construction"].casefold() for c in cases},
            {tuple(" ".join(t.casefold().split()) for t in c["turns"]) for c in cases},
        )

    return all(
        not a & b for a, b in zip(signatures(left), signatures(right), strict=True)
    )


def evaluate(cases, generations, policy, grades, *, probe, adjudicated=()):
    validate(cases)
    coverage = {c["family_id"]: c for c in cases}
    metrics, passed, full = {}, {}, {}
    reasons = set()
    for arm in ("base", "control", "candidate"):
        analysis = competence.classify(cases, generations[arm])
        if arm == "base":
            gaps = analysis["confirmed"]
        counts = defaultdict(Counter)
        passed[arm] = set()
        full[arm] = set()
        critical = 0
        rejected = set()
        rejected_turns = defaultdict(dict)
        for finding in adjudicated:
            if finding["arm"] == arm and finding["verdict"][0] == "0":
                rejected_turns[finding["case_id"]][finding["turn"]] = finding.get(
                    "reason"
                )
        for c in cases:
            grade = grades[arm]["cases"][c["id"]]
            critical += len(grade["critical"])
            for i, reason in rejected_turns[c["id"]].items():
                skills = {rule["skill"] for rule in c["criteria"][i - 1]}
                # A turn verdict cannot identify which of several skills failed.
                if len(skills) == 1:
                    rejected.add((c["family_id"], i, next(iter(skills))))
                elif (
                    reason in {"superseded_time", "stale_time"}
                    and "correction" in skills
                ):
                    rejected.add((c["family_id"], i, "correction"))
                else:
                    reasons.add("unresolved_attribution")
                    rejected.update((c["family_id"], i, skill) for skill in skills)
            if grade.get("unresolved"):
                reasons.add("unresolved_review")
            elif grade["pass"] == "111":
                full[arm].add(c["family_id"])
        for event in analysis["evidence"]:
            family, turn, skill = (event[k] for k in ("family", "turn", "skill"))
            scope = SCOPE_BY_SKILL[skill]
            origin = event["origin"]
            credit = origin == "pass" and (family, turn, skill) not in rejected
            if credit:
                passed[arm].add((family, turn, skill))
            else:
                full[arm].discard(family)
                if origin not in ("model", "pass"):
                    reasons.add(origin)
            for bucket in (scope, skill) if scope != skill else (scope,):
                counts[bucket].update(
                    total=1,
                    raw=int(event["raw"] is True),
                    final=int(event["final"] is True),
                    passed=int(credit),
                )
        metrics[arm] = {
            "scopes": {scope: dict(counts[scope]) for scope in SCOPES},
            "skills": {skill: dict(counts[skill]) for skill in SCOPE_BY_SKILL},
            "full": len(full[arm]),
            "critical": critical,
        }
        if arm == "candidate" and critical:
            reasons.add("critical")

    probe_gaps = competence.confirmed(probe["competence"]["evidence"])
    targets = sorted(probe_gaps.keys() & gaps.keys())
    if not targets:
        reasons.add("gap_not_confirmed_on_dev96")
    gains = {}
    for ref in ("base", "control"):
        lost = passed[ref] - passed["candidate"]
        gained = passed["candidate"] - passed[ref]
        for skill in {k for _, _, k in lost}:
            reasons.add("regression_" + SCOPE_BY_SKILL[skill])
        if full[ref] - full["candidate"]:
            reasons.add("regression_full_conversation")
        by_target = {}
        for skill in targets:
            families = {f for f, _, k in gained if k == skill}
            gain = sum(k == skill for _, _, k in gained) - sum(
                k == skill for _, _, k in lost
            )
            by_target[skill] = {"gain": gain, "families": len(families)}
            if gain < policy["min_gain"] or len(families) < 2:
                reasons.add("no_generalized_gain_" + skill)
            if skill in SCOPES["inflection"] | {"role"} and not any(
                coverage[f]["new_names"] for f in families
            ):
                reasons.add("no_new_name_gain_" + skill)
        gains[ref] = by_target

    return {
        "target": TARGET,
        "arms": metrics,
        "confirmed_dev96": gaps,
        "confirmed_probe": probe_gaps,
        "targets": targets,
        "gains": gains,
        "extra_passes": min(
            (
                sum(v["gain"] for v in by_target.values())
                for by_target in gains.values()
            ),
            default=0,
        ),
        "reasons": sorted(reasons),
    }
