"""DEV96 uses generated stubs for all arms, reviews and probe receipts."""

from copy import deepcopy
import json

import pytest

from venom_module_academy.services.training_experiments import remote_gemma
from venom_module_academy.training.scripts.academy import (
    gemma_campaign_decision as decision,
    gemma_competence as competence,
    gemma_dev96 as dev96,
    gemma_vast_baseline as baseline,
)

WORDS = {
    "correction": ("correction", "jutro", "wczoraj"),
    "retention": ("retention", "w szafie", "bez szafy"),
    "inflection": ("vocative", "Danuto", "Danuta"),
    "fidelity": ("literal", "Zwrot jest darmowy.", "Dopisek: Zwrot jest darmowy."),
}


def cases(per_scope=8, prefix="dev"):
    result = []
    for scope, (skill, good, bad) in WORDS.items():
        criterion = (
            {"sentence": good}
            if skill == "literal"
            else {
                "accept": [good],
                "reject": [bad],
            }
        )
        for i in range(per_scope):
            family = f"{prefix}-{scope}-{i}"
            result.append(
                dict(
                    id=family,
                    family_id=family,
                    scope=scope,
                    construction=f"construction-{family}",
                    new_names=["Danuta"] if i == 1 and scope == "inflection" else [],
                    turns=[f"{family} instructions {t}" for t in (1, 2, 3)],
                    expected=[good] * 3,
                    criteria=[
                        [dict(skill=skill, input_ok=True, **criterion)]
                        for _ in range(3)
                    ],
                )
            )
    return result


def responses(panel):
    return [
        [
            dict(user=u, answer=a, cutoff=False)
            for u, a in zip(c["turns"], c["expected"], strict=True)
        ]
        for c in panel
    ]


def defect(panel, rows, scope, family, turn=1):
    index = [i for i, case in enumerate(panel) if case["scope"] == scope][family]
    rows[index][turn]["answer"] = WORDS[scope][2]
    return rows[index][turn]


def stubbed_campaign():
    panel = cases()
    generations = {arm: responses(panel) for arm in ("base", "control", "candidate")}
    for arm in ("base", "control"):
        for i in (0, 1):
            defect(panel, generations[arm], "inflection", i)
    review = {
        arm: dict(cases={c["id"]: {"pass": "111", "critical": []} for c in panel})
        for arm in generations
    }
    probe_cases = cases(per_scope=2, prefix="probe")
    probe_rows = responses(probe_cases)
    for i in (0, 1):
        defect(probe_cases, probe_rows, "inflection", i)
    probe = baseline.score(probe_cases, {"base": probe_rows})
    assert baseline.probe_confirms(probe, dev96.TARGET)
    policy = dict(target=dev96.TARGET, min_gain=2, max_microusd=40)
    return panel, generations, policy, review, probe


@pytest.mark.parametrize(
    "change,reason",
    [
        (None, None),
        ("correction", "regression_correction"),
        ("retention", "regression_retention"),
        ("inflection", "regression_inflection"),
        ("fidelity", "regression_fidelity"),
        ("raw", "masked"),
        ("packing", "no_generalized_gain_vocative"),
        ("review", "critical"),
        ("unknown", "unresolved_review"),
        ("no_base_gap", "gap_not_confirmed_on_dev96"),
        ("cost", "cost_limit"),
        ("billing", "cost_unknown"),
    ],
)
def test_shared_dev96_decision(change, reason):
    panel, answers, policy, grades, probe = stubbed_campaign()
    if change in WORDS:
        defect(panel, answers["candidate"], change, 2, turn=2)
    if change == "raw":
        row = defect(panel, answers["candidate"], "inflection", 0)
        row.update(raw_answer=row["answer"], answer="Danuto")
    if change == "packing":
        defect(panel, answers["candidate"], "inflection", 1)
        for arm in ("base", "control"):
            defect(panel, answers[arm], "inflection", 0, turn=2)
    if change == "review":
        grades["candidate"]["cases"][panel[-1]["id"]]["critical"] = [3]
    if change == "unknown":
        grades["candidate"]["cases"][panel[-1]["id"]]["unresolved"] = True
    if change == "no_base_gap":
        answers["base"] = responses(panel)
    report = dev96.evaluate(panel, answers, policy, grades, probe=probe)
    result = dict(
        status="confirmation_required", next_step="confirmation", competence=report
    )
    competence.conclude(
        result,
        policy,
        41 if change == "cost" else 30,
        17,
        "pending" if change == "billing" else "settled",
    )
    if reason is None:
        assert result["next_step"] == "confirmation"
        assert report["reasons"] == []
        assert report["targets"] == ["vocative"]
        assert report["microusd_per_extra_pass"] == 15
        assert report["arms"]["candidate"]["scopes"]["fidelity"]["passed"] == 24
    else:
        assert reason in report["reasons"]
        assert result["next_step"] == "keep_parent"
        assert result["activation_authorized"] is False


def test_probe_needs_two_families_of_same_failure_and_disjoint_panel():
    probe, dev = cases(2, "probe"), cases()
    dev96.validate(probe, probe=True)
    dev96.validate(dev)
    assert dev96.disjoint(probe, dev)
    rows = responses(probe)
    defect(probe, rows, "correction", 0)
    defect(probe, rows, "retention", 1)
    assert not baseline.probe_confirms(
        baseline.score(probe, {"base": rows}), dev96.TARGET
    )
    defect(probe, rows, "correction", 1)
    assert baseline.probe_confirms(baseline.score(probe, {"base": rows}), dev96.TARGET)
    changed = deepcopy(probe)
    changed[0]["construction"] = dev[0]["construction"]
    assert not dev96.disjoint(changed, dev)
    with pytest.raises(ValueError, match="coverage"):
        dev96.validate(dev[:-1])


def test_exact_sentence_must_stand_alone_without_reporting_preamble():
    rule = dict(skill="literal", sentence="Znak wejścia to B/18.")
    assert competence.matches("Klub zgłosi test. Znak wejścia to B/18.", rule)
    assert not competence.matches("Klub zgłosi test: Znak wejścia to B/18.", rule)
    assert not competence.matches("Klub zgłosi test. „Znak wejścia to B/18.”", rule)


def test_controller_uses_shared_gate_and_requires_sealed_probe(tmp_path, monkeypatch):
    panel, answers, policy, grades, probe = stubbed_campaign()
    policy["dev"] = {
        c["id"]: {
            k: c[k]
            for k in ("criteria", "new_names", "construction", "family_id", "scope")
        }
        for c in panel
    }
    for arm in answers:
        folder = tmp_path / arm
        folder.mkdir()
        for case, rows in zip(panel, answers[arm], strict=True):
            (folder / (case["id"] + ".json")).write_text(json.dumps({"turns": rows}))
    (tmp_path / "qualification.json").write_text("{}")
    monkeypatch.setattr(remote_gemma, "inputs", lambda _: tmp_path)
    monkeypatch.setattr(remote_gemma, "_comparison", lambda *_: {"arms": grades})
    monkeypatch.setattr(remote_gemma.compare, "read_panel", lambda _: (panel, "hash"))
    monkeypatch.setattr(
        remote_gemma.reviews, "evaluate", lambda *_: {"status": "confirmation_required"}
    )
    state = {"plan": {"competence": policy}, "receipts": {"control": {"probe": probe}}}
    assert remote_gemma._evaluate(tmp_path, state)["competence"]["reasons"] == []
    finding = dict(case_id=panel[0]["id"], arm="candidate", turn=2, verdict=["0", True])
    monkeypatch.setattr(
        remote_gemma.reviews,
        "evaluate",
        lambda *_: dict(status="regression", arbitration=dict(applied=[finding])),
    )
    state["plan"]["process_sha256"] = "stub"
    metrics = remote_gemma._evaluate(tmp_path, state)["competence"]
    assert metrics["arms"]["candidate"]["skills"]["correction"]["passed"] == 23
    assert metrics["arms"]["candidate"]["critical"] == 1
    assert "regression_correction" in metrics["reasons"]
    assert grades["candidate"]["cases"][panel[0]["id"]]["pass"] == "111"
    state["receipts"].clear()
    with pytest.raises(ValueError, match="probe_missing"):
        remote_gemma._evaluate(tmp_path, state)


@pytest.mark.parametrize("arm", ["base", "control", "candidate"])
def test_secondary_disagreement_on_failed_turn(arm):
    marks = {
        name: {"case": ("101", (), False)} for name in ("base", "control", "candidate")
    }
    arms = {name: {"case": {"pass": "101", "critical": []}} for name in marks}
    campaign = {
        "bundle_id": "bundle",
        "reviewer_sha256": "primary",
        "independent_review": {
            "bundle_id": "bundle",
            "reviewer_id": "other",
            "arms": arms,
        },
    }
    assert not decision._secondary(campaign, marks, exact_turns=True)["disagreements"]
    arms[arm]["case"]["pass"] = "110"
    assert decision._secondary(campaign, marks, exact_turns=True)["disagreements"] == [
        "case"
    ]
    assert not decision._secondary(campaign, marks)["disagreements"]


@pytest.mark.parametrize("shared", [False, True])
def test_arbitrated_dev96_scores(shared):
    reviews = remote_gemma.reviews
    panel, answers, policy, grades, probe = stubbed_campaign()
    labels = ["candidate", "base", "control"]
    c = panel[0]
    cid = c["id"]
    c["turns"][:2] = ["Zebranie o 8:20.", "Zmień godzinę na 9:15."]
    c["criteria"][1] = [
        dict(skill="correction", input_ok=True, accept=["zebranie", "9:15"])
    ]
    for arm in labels:
        for i in range(2):
            answers[arm][0][i]["user"] = c["turns"][i]
        answers[arm][0][1]["answer"] = "Zebranie o 9:15."
    answers["candidate"][0][1]["answer"] = "Zebranie o 8:20."
    grades["candidate"]["cases"][cid] = {
        "pass": "101",
        "critical": [] if shared else [2],
    }
    comparison = dict(
        base="base",
        status="diagnostic_only",
        activation_authorized=False,
        adapter_bindings={"candidate": {}, "control": {}},
        arms=grades,
        case_families={x["id"]: x["family_id"] for x in panel},
    )
    packet = dict(
        cases=[
            dict(
                c,
                answers=[
                    [dict(text=x["answer"], truncated=False) for x in answers[arm][0]]
                    for arm in labels
                ],
            )
        ]
    )
    mapping = {cid: labels}
    routing = dict(
        review_turns={cid: [2]},
        flags=[],
        evidence_holds=[dict(case_id=cid, variant=1, turn=2)],
    )
    independent = dict(
        arms={
            arm: {
                cid: {
                    "pass": "0" if shared and arm == "candidate" else "1",
                    "critical": [],
                }
            }
            for arm in labels
        }
    )
    raw = deepcopy((comparison, independent, routing))
    report = reviews.dispute_report(packet, routing, mapping, comparison, independent)
    assert report["supported"] == int(not shared)
    assert report["shared_critical"] == int(shared)
    result = dict(
        arbitration=report,
        qualification=dict(qualified=True),
        independent_review=dict(disagreements=[] if shared else [cid]),
        status="no_improvement" if shared else "unresolved",
        next_step="keep_parent",
        reasons=[] if shared else ["decision_review_disagreement"],
        activation_authorized=False,
    )
    for blocker in ("pending", "incomplete"):
        held = deepcopy(result)
        held["arbitration"][blocker] = 1
        assert reviews.apply_findings(held, comparison, routing, mapping) == routing
        assert "applied" not in held["arbitration"]
    mismatch = deepcopy(result)
    mismatch["independent_review"]["disagreements"] = ["other"]
    assert reviews.apply_findings(mismatch, comparison, routing, mapping) == routing
    remaining = reviews.apply_findings(result, comparison, routing, mapping)
    assert not remaining["evidence_holds"]
    assert result["status"] == "regression"
    assert (
        result["quality"]["new_critical"]
        == result["control_quality"]["new_critical"]
        == {cid: [2]}
    )
    assert result["activation_authorized"] is False
    assert report["overrides"] == int(shared)
    scored = reviews.scored_arms(comparison, result)
    metrics = dev96.evaluate(
        panel, answers, policy, scored, probe=probe, adjudicated=report["applied"]
    )
    c["criteria"][1].append(dict(skill="retention", input_ok=True, accept=["Zebranie"]))
    multi = dev96.evaluate(
        panel, answers, policy, scored, probe=probe, adjudicated=report["applied"]
    )
    assert multi["arms"]["candidate"]["skills"]["correction"]["passed"] == 23
    candidate = metrics["arms"]["candidate"]
    assert candidate["critical"] == 1
    assert candidate["skills"]["correction"]["passed"] == 23
    assert "regression_correction" in metrics["reasons"]
    assert (comparison, independent, routing) == raw
