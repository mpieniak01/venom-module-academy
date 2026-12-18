"""Offline, evidence-based Polish DEV analysis. Never rewrite a model answer."""

from collections import Counter, defaultdict
from unicodedata import normalize
import re

from venom_module_academy.services.gemma4_operator.material import (
    digest,
    prepare_material,
)

SKILLS = {
    "grammar",
    "vocative",
    "name",
    "role",
    "retention",
    "correction",
    "literal",
    "place",
    "message",
}


def norm(text):
    return normalize("NFC", text.strip())


# Regular Polish adjective paradigms. Compare against a supplied phrase,
# never infer the gender of a noun from its spelling alone.
_ADJECTIVE_ENDINGS = (
    ("y", "a", "ą", "e", "ego", "emu", "ej", "ym", "ych", "ymi"),
    ("i", "a", "ą", "ie", "iego", "iemu", "iej", "im", "ich", "imi"),
    ("i", "ia", "ią", "ie", "iego", "iemu", "iej", "im", "ich", "imi"),
)


def _same_adjective(expected, actual):
    if expected == actual:
        return False
    for endings in _ADJECTIVE_ENDINGS:
        for ending in endings:
            if not expected.endswith(ending):
                continue
            stem = expected[: -len(ending)]
            if len(stem) < 2:
                continue
            if endings[0] == "i" and stem.endswith(("k", "g")) != ("a" in endings):
                continue
            suffix = actual[len(stem) :]
            if not actual.startswith(stem) or suffix not in endings:
                continue
            # A plural nominative and a singular genitive can share the noun
            # surface form. Do not decide this contrast without case context.
            plural, genitive, feminine = endings[3], endings[4], endings[6]
            if {ending, suffix} in (
                {plural, genitive},
                {plural, feminine},
                {endings[1], feminine},
            ):
                return False
            return True
    return False


def grammar_conflict(text, rule):
    """Prove an incompatible modifier with a fixed, unambiguous noun form."""
    if rule.get("skill") != "grammar" or rule.get("input_ok") is not True:
        return False
    value = norm(text).casefold()
    if any(ch in value for ch in """"„”«»‘’'`"""):
        return False
    for phrase in rule.get("accept", []):
        words = norm(phrase).casefold().split()
        if len(words) < 2 or not all(word.isalpha() for word in words):
            continue
        adjective, noun = words[-2:]
        if len(re.findall(rf"(?<![\w-]){re.escape(noun)}(?![\w-])", value)) != 1:
            continue
        prefix = "".join(re.escape(word) + r"\s+" for word in words[:-2])
        match = re.search(
            rf"(?<![\w-]){prefix}([^\W\d_]+)\s+{re.escape(noun)}(?![\w-])", value
        )
        if match and _same_adjective(adjective, match[1]):
            return True
    return False


def matches(text, rule):
    """Only explicit literal instructions require exact equality."""
    if rule["skill"] not in SKILLS:
        raise ValueError("unknown_skill")
    if "exact" in rule:
        if rule["skill"] != "literal" or not norm(rule["exact"]):
            raise ValueError("unexpected_exact")
        return norm(text) == norm(rule["exact"])
    if "sentence" in rule:
        if rule["skill"] != "literal" or not norm(rule["sentence"]):
            raise ValueError("unexpected_sentence")
        sentence = re.escape(norm(rule["sentence"]))
        return bool(
            re.search(r"(?:^|[.!?] +|\n+)" + sentence + r"(?=\s|$)", norm(text))
        )
    if not rule.get("accept"):
        raise ValueError("missing_criterion")
    for key in ("accept", "reject", "require"):
        if not isinstance(rule.get(key, []), list) or any(
            not norm(x) for x in rule.get(key, [])
        ):
            raise ValueError("invalid_criterion")

    def contains(phrase, *, ignore_case=False):
        if not norm(phrase):
            raise ValueError("empty_criterion")
        return bool(
            re.search(
                r"(?<!\w)" + re.escape(norm(phrase)) + r"(?!\w)",
                norm(text),
                flags=re.IGNORECASE if ignore_case else 0,
            )
        )

    if any(
        contains(x, ignore_case=rule["skill"] == "grammar")
        for x in rule.get("reject", [])
    ):
        return False
    accepted = any(
        contains(x, ignore_case=rule["skill"] == "grammar") for x in rule["accept"]
    )
    if not accepted and grammar_conflict(text, rule):
        return False
    if accepted and all(
        contains(phrase, ignore_case=True) for phrase in rule.get("require", [])
    ):
        return True
    # Absence of an expected formulation is ambiguous.
    opinions = rule.get("opinions", {}).get(digest(norm(text)), {})
    votes = list(opinions.values())
    if len(votes) >= 2 and all(type(v) is bool and v == votes[0] for v in votes):
        return votes[0]
    return None


def classify(cases, generations):
    evidence = []

    for case, rows in zip(cases, generations, strict=True):
        family = case["family_id"]
        for turn, (row, rules) in enumerate(
            zip(rows, case["criteria"], strict=True), 1
        ):
            if not rules or row["cutoff"] or row["user"] != case["turns"][turn - 1]:
                raise ValueError("incomplete_evidence")
            before = len(evidence)
            for rule in rules:
                skill = rule["skill"]
                final = matches(row["answer"], rule)
                raw = matches(row.get("raw_answer", row["answer"]), rule)
                if rule.get("input_ok") is not True:
                    origin = "input" if rule.get("input_ok") is False else "unknown"
                elif None in (raw, final):
                    origin = "unresolved"
                elif raw != final:
                    origin = "masked" if final else "processing"
                elif not raw:
                    origin = "model"
                else:
                    origin = "pass"
                evidence.append(
                    dict(
                        family=family,
                        turn=turn,
                        skill=skill,
                        origin=origin,
                        raw=raw,
                        final=final,
                        answer_sha256=digest(norm(row["answer"])),
                        raw_sha256=digest(norm(row.get("raw_answer", row["answer"]))),
                        criterion_sha256=digest(rule),
                    )
                )
            current = evidence[before:]
            if any(r["skill"] == "role" and r["origin"] != "pass" for r in current):
                for event in current:
                    if (
                        event["skill"] in {"name", "grammar", "vocative"}
                        and event["origin"] == "model"
                    ):
                        event["origin"] = "role_confounded"
    return dict(evidence=evidence, confirmed=confirmed(evidence))


def confirmed(evidence):
    failures = defaultdict(set)
    for row in evidence:
        if row["origin"] == "model" and row["skill"] in SKILLS:
            failures[row["skill"]].add(row["family"])
    return {k: len(v) for k, v in failures.items() if len(v) >= 2}


def choose(analysis, priorities):
    scores = {}
    if analysis["confirmed"] != confirmed(analysis["evidence"]):
        raise ValueError("invalid_diagnosis")
    for skill, count in analysis["confirmed"].items():
        impact, cost = priorities.get(skill, (1, 1))
        if not (0 < impact <= 100 and 0 < cost <= 10**12):
            raise ValueError("invalid_priority")
        scores[skill] = count * impact / cost
    return min(scores, key=lambda key: (-scores[key], key), default=None)


def material(analysis, archive, dev, *, min_gain, max_microusd, priorities=None):
    """Select approved archive examples. Keep a shared validation and retention set."""
    target = choose(analysis, priorities or {})
    if not target:
        raise ValueError("no_confirmed_skill")
    return _material(
        target,
        archive,
        dev,
        min_gain=min_gain,
        max_microusd=max_microusd,
        diagnosis_sha256=digest(analysis),
    )


def dev96_material(archive, dev, *, min_gain, max_microusd):
    from . import gemma_dev96

    return _material(
        gemma_dev96.TARGET, archive, dev, min_gain=min_gain, max_microusd=max_microusd
    )


def _material(target, archive, dev, *, min_gain, max_microusd, diagnosis_sha256=None):
    from . import gemma_dev96

    broad = target == gemma_dev96.TARGET
    tags = (
        ("criteria", "new_names", "construction", "family_id", "scope")
        if broad
        else ("criteria", "new_names", "construction", "family_id")
    )
    policy = dict(
        target=target,
        min_gain=min_gain,
        max_microusd=max_microusd,
        dev={c["id"]: {k: c[k] for k in tags} for c in dev},
    )
    annotated(dev, policy)
    reserved = {
        key: {c[key].casefold() for c in dev} for key in ("family_id", "construction")
    }
    unseen = {name.casefold() for c in dev for name in c["new_names"]}
    selected = defaultdict(list)
    for item in archive:
        if item.get("approved") is not True or not item.get("source"):
            continue
        row = item["record"]
        if row["language"] != "pl" or row["split"] not in ("train", "validation"):
            continue
        if (
            not item["construction"].strip()
            or not row["messages"]
            or not (row["messages"][-1].get("content") or "").strip()
        ):
            continue
        if (
            row["problem_group"].casefold() in reserved["family_id"]
            or item["construction"].casefold() in reserved["construction"]
            or unseen.intersection(n.casefold() for n in item["names"])
            or any(
                re.search(
                    r"(?<!\w)" + re.escape(n) + r"(?!\w)",
                    (m.get("content") or "").casefold(),
                )
                for m in row["messages"]
                for n in unseen
            )
        ):
            continue
        group = "validation" if row["split"] == "validation" else item["skill"]
        selected[group].append(item)
    groups = tuple(gemma_dev96.SCOPES) if broad else (target,)
    if broad and any(
        len({x["construction"] for x in selected[group]}) < 2
        or len({x["record"]["problem_group"] for x in selected[group]}) < 2
        for group in groups
    ):
        raise ValueError("insufficient_dev96_material_diversity")
    focus = [x for group in groups for x in selected[group]]
    if (
        len({x["construction"] for x in focus}) < 2
        or len({x["record"]["problem_group"] for x in focus}) < 2
        or not selected["protect"]
        or not selected["validation"]
        or not unseen
    ):
        raise ValueError("insufficient_diversity")
    if target in {"name", "vocative", "role"}:
        pairs = {(name, x["role"]) for x in focus for name in x["names"]}
        if not all(
            max(Counter(p[i] for p in pairs).values(), default=0) >= 2 for i in (0, 1)
        ):
            raise ValueError("insufficient_role_variation")
    arms = {}
    provenance = {}
    if not selected["general"]:
        raise ValueError("missing_examples")
    for arm, examples in (("control", selected["general"]), ("candidate", focus)):
        train = selected["protect"] + examples
        splits = {
            "train": [x["record"] for x in train],
            "validation": [x["record"] for x in selected["validation"]],
        }
        prepare_material(splits)
        arms[arm] = splits
        provenance[arm] = [
            dict(
                id=x["record"]["record_id"],
                source=x["source"],
                family=x["record"]["problem_group"],
                construction=x["construction"],
                skill=x["skill"],
                **{
                    k: x[k]
                    for k in ("source_sha256", "original_sha256", "adapted")
                    if k in x
                },
            )
            for x in train + selected["validation"]
        ]
    return dict(
        kind="gemma_program_focus",
        focus=target,
        dev_digest=digest(dev),
        competence=policy,
        arms=arms,
        provenance=provenance,
        reserved={k: sorted(v) for k, v in reserved.items()},
        new_names=sorted(unseen),
        **({"diagnosis_sha256": diagnosis_sha256} if diagnosis_sha256 else {}),
        training_started=False,
    )


def annotated(cases, policy):
    from . import gemma_dev96

    target = policy["target"]
    broad = target == gemma_dev96.TARGET
    if (not broad and target not in SKILLS) or any(
        type(policy[k]) is not int or policy[k] <= 0
        for k in ("min_gain", "max_microusd")
    ):
        raise ValueError("invalid_skill_policy")
    result = []
    for case in cases:
        tags = policy["dev"][case["id"]]
        if (
            tags["family_id"] != case["family_id"]
            or not tags["construction"].strip()
            or not isinstance(tags["new_names"], list)
            or any(not n.strip() for n in tags["new_names"])
        ):
            raise ValueError("dev_family_changed")
        result.append(
            {
                **case,
                "criteria": tags["criteria"],
                "new_names": tags["new_names"],
                "construction": tags["construction"],
                **({"scope": tags["scope"]} if broad else {}),
            }
        )
    if broad:
        if set(policy["dev"]) != {case["id"] for case in cases}:
            raise ValueError("dev96_policy_panel_changed")
        gemma_dev96.validate(result)
        if not any(c["new_names"] for c in result):
            raise ValueError("missing_transfer_cases")
        return result
    if not any(
        c["new_names"]
        and any(
            r["skill"] == policy["target"] for rules in c["criteria"] for r in rules
        )
        for c in result
    ):
        raise ValueError("missing_transfer_cases")
    validate(result, policy["target"])
    return result


def validate(cases, target):
    families = set()
    for c in cases:
        for rules, _ in zip(c["criteria"], c["turns"], strict=True):
            if not rules or len({r["skill"] for r in rules}) != len(rules):
                raise ValueError("invalid_skill_criteria")
            for r in rules:
                matches("", r)
                if r["skill"] == target and r.get("input_ok") is True:
                    families.add(c["family_id"])
    if len(families) < 2:
        raise ValueError("insufficient_skill_families")


def evaluate(cases, generations, policy, grades):
    target = policy["target"]
    metrics = {}
    passed = {}
    reasons = set()
    new_families = {c["family_id"] for c in cases if c["new_names"]}
    for arm in ("base", "control", "candidate"):
        rows = classify(cases, generations[arm])["evidence"]
        counts = defaultdict(Counter)
        passed[arm] = set()
        full = set()
        critical = 0
        for c in cases:
            grade = grades[arm]["cases"][c["id"]]
            critical += len(grade["critical"])
            if grade.get("unresolved"):
                reasons.add("unresolved_review")
            if not grade.get("unresolved") and "0" not in grade["pass"]:
                full.add(c["family_id"])
        for row in rows:
            key = row["skill"]
            family = row["family"]
            origin = row["origin"]
            if origin != "pass":
                full.discard(family)
            if origin not in ("pass", "model"):
                reasons.add(origin)
            elif origin == "pass":
                passed[arm].add((family, row["turn"], key))
            buckets = [key]
            if key == target:
                buckets.append("new_construction")
                if family in new_families:
                    buckets.append("new_name")
            for bucket in buckets:
                counts[bucket].update(
                    total=1,
                    raw=int(row["raw"] is True),
                    final=int(row["final"] is True),
                    passed=int(origin == "pass"),
                )
        metrics[arm] = dict(skills=dict(counts), full=len(full), critical=critical)
        if arm == "candidate" and critical:
            reasons.add("critical")
    gains = {}
    for ref in ("base", "control"):
        if any(
            k != target or k in {"role", "correction", "retention", "literal"}
            for _, _, k in passed[ref] - passed["candidate"]
        ):
            reasons.add("regression")
        for bucket in (target, "new_name", "new_construction"):
            gain = metrics["candidate"]["skills"].get(bucket, {}).get(
                "passed", 0
            ) - metrics[ref]["skills"].get(bucket, {}).get("passed", 0)
            gains.setdefault(ref, {})[bucket] = gain
            if gain < (policy["min_gain"] if bucket == target else 1):
                reasons.add("no_gain_" + bucket)
    return dict(target=target, arms=metrics, gains=gains, reasons=sorted(reasons))


def conclude(result, policy, cost, elapsed, billing):
    report = result["competence"]
    reasons = set(report["reasons"])
    if billing == "pending":
        reasons.add("cost_unknown")
    elif cost > policy["max_microusd"]:
        reasons.add("cost_limit")
    gain = (
        report["extra_passes"]
        if "extra_passes" in report
        else min(g[report["target"]] for g in report["gains"].values())
    )
    report["microusd_per_extra_pass"] = (
        round(cost / gain, 2) if gain > 0 and billing != "pending" else None
    )
    report.update(
        cost_microusd=cost if billing != "pending" else None,
        elapsed_seconds=elapsed,
        billing=billing,
        reasons=sorted(reasons),
    )
    if reasons:
        if result["status"] == "confirmation_required":
            result["status"] = (
                "unresolved" if "cost_unknown" in reasons else "keep_parent"
            )
        result.update(
            next_step="keep_parent",
            activation_authorized=False,
            reasons=sorted(set(result.get("reasons", [])) | reasons),
        )
