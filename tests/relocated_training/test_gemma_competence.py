"""Small synthetic fixtures, no provider, model or external reviewer."""

import json
import sys
import pytest

from venom_module_academy.training.scripts.academy import (
    gemma_competence as skills,
    gemma_program,
    gemma_vast_baseline as baseline,
)


def dev():
    return [
        dict(
            id=f"task{i}",
            family_id=f"dev-{i}",
            turns=[f"napisz {i}", "zachowaj", "dalej"],
            expected=["Dzień dobry, Olgo", "Ewa", "koniec"],
            new_names=["Olga"] if i else [],
            construction=f"new{i}",
            criteria=[
                [
                    dict(
                        skill="vocative",
                        accept=["Olgo"],
                        reject=["Olga"],
                        input_ok=True,
                    )
                ],
                [dict(skill="role", accept=["Ewa"], reject=["Adam"], input_ok=True)],
                [dict(skill="literal", exact="koniec", input_ok=True)],
            ],
        )
        for i in range(2)
    ]


def rows(word="Olga"):
    return [
        [
            dict(user=t, answer=a, cutoff=False)
            for t, a in zip(c["turns"], [word, "Ewa", "koniec"], strict=True)
        ]
        for c in dev()
    ]


def diagnosis():
    return baseline.score(dev(), {"base": rows()})["competence"]


def test_repeated_midturn_gap_not_paraphrase_or_mixed_causes():
    assert diagnosis()["confirmed"] == {"vocative": 2}
    assert not baseline.score(dev(), {"base": rows("Witaj, Olgo!")})["gap_confirmed"]
    cases = dev()
    cases[1]["family_id"] = cases[0]["family_id"]
    assert not skills.classify(cases, rows())["confirmed"]
    data = rows()
    data[0][0]["answer"] = "Olgo"
    data[0][1]["answer"] = "Adam"
    assert not skills.classify(dev(), data)["confirmed"]


@pytest.mark.parametrize(
    "input_ok,raw,final,cause",
    [
        (False, "Olga", "Olga", "input"),
        (None, "Olga", "Olga", "unknown"),
        (True, "Olgo", "Olga", "processing"),
        (True, "Olga", "Olgo", "masked"),
        (True, "Hej", "Hej", "unresolved"),
    ],
)
def test_origin(input_ok, raw, final, cause):
    cases = dev()
    cases[0]["criteria"][0][0]["input_ok"] = input_ok
    data = rows()
    data[0][0].update(answer=final, raw_answer=raw)
    report = skills.classify(cases, data)
    assert report["evidence"][0]["origin"] == cause
    assert not report["confirmed"]


def example(i, skill, name, role, split="train"):
    return dict(
        approved=True,
        source="fixture",
        skill=skill,
        names=[name],
        role=role,
        construction=f"form{i}",
        record=dict(
            language="pl",
            tools=[],
            split=split,
            training_allowed=split == "train",
            record_id=f"row{i}",
            problem_group=f"group-{i}",
            messages=[
                dict(role="user", content=f"{role} {name} {i}"),
                dict(role="assistant", content=f"Gotowe {name}."),
            ],
        ),
    )


def archive():
    return [
        example(1, "vocative", "A", "to"),
        example(2, "vocative", "A", "from"),
        example(3, "vocative", "B", "to"),
        example(4, "protect", "C", "copy"),
        example(5, "general", "D", "from"),
        example(6, "general", "E", "to", "validation"),
        example(7, "vocative", "Olga", "to"),
    ]


def test_program_exports_only_disjoint_approved_material(tmp_path, monkeypatch):
    cfg = dict(min_gain=1, max_microusd=40)
    for k, data in dict(
        measurement=dict(competence=diagnosis()), archive=archive(), dev=dev()
    ).items():
        path = tmp_path / f"{k}.json"
        path.write_text(json.dumps(data))
        cfg[k] = str(path)
    job = tmp_path / "job.json"
    job.write_text(json.dumps(cfg))
    target = tmp_path / "focus.json"
    monkeypatch.setattr(
        sys, "argv", ["program", "--competence", str(job), "--output", str(target)]
    )
    gemma_program.main()
    focus = json.loads(target.read_text())
    assert focus["focus"] == "vocative"
    assert focus["new_names"] == ["olga"]
    assert focus["arms"]["candidate"] == json.loads(
        (tmp_path / "focus-candidate.json").read_text()
    )
    assert [r["record_id"] for r in focus["arms"]["candidate"]["train"]] == [
        "row4",
        "row1",
        "row2",
        "row3",
    ]
    assert (
        focus["arms"]["control"]["validation"]
        == focus["arms"]["candidate"]["validation"]
    )


def test_template_substitution_rejected():
    examples = archive()
    for item in examples:
        item["construction"] = "same"
    with pytest.raises(ValueError, match="diversity"):
        skills.material(diagnosis(), examples, dev(), min_gain=1, max_microusd=40)


@pytest.mark.parametrize(
    "failure", ["none", "role", "mask", "known_only", "cost", "pending", "critical"]
)
def test_skill_gate(failure):
    policy = dict(target="vocative", min_gain=1, max_microusd=40)
    candidate = rows("Olgo")
    if failure == "role":
        candidate[0][1]["answer"] = "Adam"
    if failure == "mask":
        candidate[1][0]["raw_answer"] = "Olga"
    if failure == "known_only":
        candidate[1][0]["answer"] = "Olga"
    generations = dict(base=rows(), control=rows(), candidate=candidate)
    grades = {
        arm: dict(cases={c["id"]: {"pass": "111", "critical": []} for c in dev()})
        for arm in generations
    }
    if failure == "critical":
        grades["candidate"]["cases"]["task0"]["critical"] = [1]
    result = dict(
        status="confirmation_required",
        next_step="confirmation",
        competence=skills.evaluate(dev(), generations, policy, grades),
    )
    skills.conclude(
        result,
        policy,
        41 if failure == "cost" else 40,
        13,
        "pending" if failure == "pending" else "settled",
    )
    assert result["next_step"] == (
        "confirmation" if failure == "none" else "keep_parent"
    )


def test_review_disagreement_is_not_a_model_error():
    rule = dict(
        skill="grammar",
        accept=["wzorzec"],
        opinions={skills.digest("inna forma"): {"first": True, "second": False}},
    )
    assert skills.matches("inna forma", rule) is None
    rule["opinions"][skills.digest("inna forma")]["second"] = True
    assert skills.matches("inna forma", rule) is True
    assert skills.matches("inna odpowiedź", rule) is None


def test_wrong_person_does_not_confirm_a_language_gap():
    cases = dev()
    for case in cases:
        case["criteria"][0].append(
            dict(skill="role", accept=["Ewa"], reject=["Olga"], input_ok=True)
        )
    assert skills.classify(cases, rows())["confirmed"] == {"role": 2}


def test_rank_repeatable_issues_by_impact_and_cost():
    data = rows()
    for row in data:
        row[1]["answer"] = "Adam"
    report = skills.classify(dev(), data)
    assert skills.choose(report, {"role": (2, 1)}) == "role"
    assert skills.choose(report, {"role": (2, 3)}) == "vocative"


def test_dev_pilot_cli_does_not_resolve_other_panels(tmp_path, monkeypatch):
    cfg = tmp_path / "job.json"
    cfg.write_text('{"dev":"dev.json"}')
    output = tmp_path / "plan.json"
    monkeypatch.setattr(
        sys, "argv", ["program", "--dev-pilot", str(cfg), "--output", str(output)]
    )
    monkeypatch.setattr(
        gemma_program, "_prepare", lambda spec, splits: dict(splits=list(splits))
    )
    gemma_program.main()
    assert json.loads(output.read_text())["splits"] == ["dev"]


@pytest.mark.parametrize(
    ("phrase", "wrong"),
    [
        ("zielony zeszyt", "zieloną zeszyt"),
        ("ciężki bagaż", "ciężkie bagaż"),
        ("długa droga", "długi droga"),
        ("letnie ubranie", "letnia ubranie"),
        ("na wysoką półkę", "na wysoki półkę"),
        ("małym kubkiem", "małą kubkiem"),
        ("białych kwiatów", "białym kwiatów"),
        ("cienkie szkło", "cienką szkło"),
        ("ostatnią stronę", "ostatni stronę"),
    ],
)
def test_grammar_agreement(phrase, wrong):
    rule = dict(skill="grammar", input_ok=True, accept=[phrase])
    assert skills.matches(phrase.capitalize() + ".", rule) is True
    assert skills.matches("Wybierz " + wrong + ".", rule) is False
    assert skills.matches(wrong, dict(rule, input_ok=False)) is None
    assert skills.matches(wrong, dict(rule, skill="retention")) is None
    assert skills.matches(wrong, dict(rule, accept=[phrase, wrong])) is True


@pytest.mark.parametrize(
    "answer",
    [
        "Z zielonym zeszytem.",
        "Seledynowy zeszyt.",
        "Zieloną okładkę i zeszyt.",
        "Błąd to „zieloną zeszyt”.",
        "Zieloną, zeszyt.",
        "Zieloną zeszyt i zeszyt.",
        "Zieloną zeszytową.",
        "Ciemno-zieloną zeszyt.",
        "Zieloną zeszyt-test.",
    ],
)
def test_grammar_abstains_without_unique_pair(answer):
    assert (
        skills.matches(
            answer, dict(skill="grammar", input_ok=True, accept=["zielony zeszyt"])
        )
        is None
    )


@pytest.mark.parametrize(
    ("phrase", "answer"),
    [
        ("nowe mieszkania", "Szukam nowego mieszkania."),
        ("cienkie książki", "Nie ma cienkiej książki."),
    ],
)
def test_grammar_ambiguous_noun_case(phrase, answer):
    assert (
        skills.matches(answer, dict(skill="grammar", input_ok=True, accept=[phrase]))
        is None
    )
