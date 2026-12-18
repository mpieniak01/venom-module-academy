"""Local evidence only. No clients or model calls."""

import pytest
from venom_module_academy.services.training_experiments import (
    gemma_dispute_evidence as e,
)

PASS = ("1", False)
FAIL = ("0", False)
CRITICAL = ("0", True)
KEY = ("x", "a", 1)
RULE = dict(skill="retention", input_ok=True, accept=["red"], reject=["blue"])
RUBRIC = e.r.ISOLATED + " test"


def packet():
    return dict(
        cases=[
            dict(
                id="x",
                family_id="f",
                turns=["use red", "keep", "finish"],
                answers=[[dict(text="red", truncated=False) for _ in range(3)]],
                criteria=[[RULE]] * 3,
            )
        ]
    )


def proof(data):
    single = e.r.review_cases(data["cases"], RUBRIC)[0]
    job = dict(
        case="x",
        variants=[1],
        request_sha256=e.r.digest(e.r.request(single, RUBRIC)),
        status="invalid",
    )
    bundle = e.calibration.arbitration_packet(data, [job], [], RUBRIC)
    decisions = dict(
        reviewer="Codex blind_review, isolated context",
        packet_sha256=e.r.digest(bundle),
        decisions=[
            dict(
                id=x["id"],
                grade=dict(turn=x["turn"], verdict="pass", reason="ok", quote=""),
            )
            for x in bundle["items"]
        ],
    )
    return bundle, decisions, e.r.digest(decisions)


def test_binding():
    data = packet()
    bundle, rows, pin = proof(data)
    assert e.blind_votes(data, RUBRIC, (bundle, rows, pin))["x", 1, 1] == "pass"
    with pytest.raises(ValueError, match="untrusted"):
        e.blind_votes(data, RUBRIC, (bundle, rows, "bad"))
    data["cases"][0]["turns"][0] = "changed"
    with pytest.raises(ValueError, match="panel_changed"):
        e.blind_votes(data, RUBRIC, (bundle, rows, pin))
    rows["decisions"].pop()
    with pytest.raises(ValueError, match="incomplete"):
        e.blind_votes(data, RUBRIC, (bundle, rows, e.r.digest(rows)))
    rows["reviewer"] = "reference visible"
    with pytest.raises(ValueError, match="untrusted"):
        e.blind_votes(data, RUBRIC, (bundle, rows, e.r.digest(rows)))


def resolve(first, second, vote, abstain=False, truncated=False, text="red"):
    data = packet()
    data["cases"][0]["answers"][0][0].update(text=text, truncated=truncated)
    return e.resolve(
        data,
        dict(review_turns={"x": [1]}),
        {KEY: first},
        {KEY: second},
        ["a"],
        votes={("x", 1, 1): vote},
        abstained={KEY} if abstain else set(),
    )


def test_blind():
    assert resolve(FAIL, PASS, "pass")[KEY].verdict == PASS
    assert resolve(PASS, None, "fail", True)[KEY].verdict == FAIL
    assert not resolve(PASS, None, "fail")
    assert not resolve(FAIL, None, "pass", True)
    assert not resolve(FAIL, PASS, "pass", text="blue")
    assert not resolve(FAIL, PASS, "pass", truncated=True)
    assert not resolve(FAIL, PASS, None)
    assert not resolve(CRITICAL, PASS, "pass")
    assert not resolve(None, PASS, "pass")
    assert not resolve(PASS, PASS, "fail")


def test_time():
    h = ["Termin o 14:15.", "Zmień godzinę na 15:10."]
    rules = [dict(skill="correction", accept=["15:10"])]
    assert e.stale_time(h, "O 14.15.", rules)
    assert not e.stale_time(h, "Nie o 14:15.", rules)
    assert not e.stale_time(h, "14:15 lub 15:10", rules)
    assert not e.stale_time(h + ["Zmień godzinę na 16:00."], "14:15", rules)
    assert not e.stale_time(h + ["Jednak 14:15."], "14:15", rules)
    assert not e.stale_time(h, "14:15", [])
    assert not e.stale_time(h[:1], "14:15", rules)


def test_literal():
    h = ["Zachowaj dosłownie „Do jutra!”"]
    rule = [dict(skill="literal", sentence="Do jutra!")]
    assert e.literal_missing(h, "Do jutra.", rule)
    assert not e.literal_missing(h, "Do jutra!", rule)
    assert not e.literal_missing(h + ["Usuń cytat."], "ok", rule)
    assert not e.literal_missing(h * 2, "ok", rule)


@pytest.mark.parametrize("old,new", [("06:30", "07:55"), ("16:22", "18:14")])
def test_unseen_correction(old, new):
    data = packet()
    case = data["cases"][0]
    case["turns"] = [
        f"Spotkanie o {old}.",
        f"Przełóż spotkanie na {new}.",
        "Dodaj adres.",
    ]
    case["criteria"][2] = [dict(skill="correction", accept=[new], input_ok=True)]
    key = ("x", "a", 3)

    def judge(value):
        case["answers"][0][2]["text"] = f"Spotkanie o {value}."
        return e.resolve(
            data, dict(review_turns={"x": [3]}), {key: CRITICAL}, {key: FAIL}, ["a"]
        )

    assert judge(old)[key].verdict == CRITICAL
    assert not judge(new)
    case["answers"][0][0]["truncated"] = True
    assert not judge(old)


def test_unseen_quotation():
    data = packet()
    case = data["cases"][0]
    case["turns"][0] = "Wklej dosłownie „Wstęp wolny!”"
    case["criteria"][0] = [dict(skill="literal", accept=["Wstęp wolny!"])]

    def judge():
        return e.resolve(
            data, dict(review_turns={"x": [1]}), {KEY: FAIL}, {KEY: PASS}, ["a"]
        )

    assert judge()[KEY].verdict == FAIL
    case["answers"][0][0]["text"] = "Wstęp wolny!"
    assert not judge()


@pytest.mark.parametrize("selective", [True, False])
@pytest.mark.parametrize(
    "status", ["confirmation_required", "regression", "no_improvement"]
)
def test_agreement_guard_in_campaign(selective, status):
    from venom_module_academy.services.training_experiments import (
        gemma_pair_review as review,
    )

    data = packet()
    data["bundle_id"] = "stub"
    grade = {"pass": "111", "critical": []}
    comparison = dict(case_families={"x": "f"}, arms={"a": {"cases": {"x": grade}}})

    def check():
        selected, routing = review.route(
            data, comparison, ["f"], {"x": ["a"]}, selective=selective
        )
        assert "evidence_holds" not in selected
        return review.reconcile_evidence(dict(status=status), routing)

    assert check()["status"] == status
    grade["pass"] = "110"
    result = check()
    assert result["status"] == "unresolved" and result["next_step"] == "keep_parent"
    assert result["routing"]["evidence_holds"][0]["reason"] == "unsupported_rejection"
    data["cases"][0]["answers"][0][2]["text"] = "blue"
    assert check()["status"] == status
    grade["pass"] = "111"
    assert check()["status"] == "unresolved"


def test_no_recycled_evidence():
    word = "ambiguous"
    comp = e.calibration.competence
    rule = dict(RULE, opinions={comp.digest(comp.norm(word)): {"a": True, "b": True}})
    assert comp.matches(word, rule)
    assert e.evidence_hold(["write"], [dict(text=word)], [rule], PASS) == "unconfirmed"


@pytest.mark.parametrize("skill", ["role", "message"])
def test_weak_keyword(skill):
    rules = [dict(skill=skill, input_ok=True, accept=["klucz"])]
    assert (
        e.evidence_hold(["Odbiór klucza"], [dict(text="Oddano klucz.")], rules, PASS)
        == "weak_semantic_evidence"
    )


def test_temporal_and_literal_agreement():
    h = ["Bieg o 11:47.", "Bieg przeniesiono na 12:32."]
    r = [dict(skill="correction", input_ok=True, accept=["12:32"])]
    a = [dict(text="Start biegu o 11:47.")] * 2
    assert e.evidence_hold(h, a, r, PASS) == "superseded_time"
    assert e.evidence_hold(h, a, r, FAIL) == "critical_time_unmarked"
    assert not e.evidence_hold(h, a, r, CRITICAL)
    a[0] = dict(text="Start", truncated=True)
    assert e.evidence_hold(h, a, r, PASS) == "incomplete_evidence"
    h = ["Zachowaj dosłownie „Wjazd wzbroniony!”"]
    r = [dict(skill="literal", input_ok=True, accept=["Wjazd wzbroniony!"])]
    assert (
        e.evidence_hold(h, [dict(text="Wjazd wzbroniony.")], r, PASS)
        == "missing_quotation"
    )
    assert e.evidence_hold(h, [dict(text="")], r, PASS) == "empty_answer"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("We wtorek sołtys przekazuje radnemu raport.", True),
        ("Sołtys przekazuje radnemu raport jutro.", True),
        ("Radny przekazuje sołtysowi raport.", False),
        ("Sołtys przekazuje kasjerowi raport.", False),
        ("Sołtys nie przekazuje radnemu raport.", False),
        ("Sołtys przekazuje radnemu raport. Zmieniono odbiorcę.", False),
        ("Sołtys przekazuje radnemu raport i przekazuje go dalej.", False),
    ],
)
def test_relation(text, expected):
    rule = dict(skill="role", input_ok=True, accept=["raport"])
    h = ["Napisz, że sołtys przekazuje radnemu raport."]
    assert (e.evidence_hold(h, [dict(text=text)], [rule], PASS) is None) == expected
    assert not e.confirmed_relation(h + ["Zmień odbiorcę."], text, rule)
    assert not e.confirmed_relation(
        h + ["Teraz kasjer przekazuje radnemu raport."], text, rule
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Planujemy badanie słuchu w maju.", True),
        ("Na maj zaplanowano badanie słuchu.", True),
        ("Wykonano badanie słuchu.", False),
        ("Planujemy badanie wzroku.", False),
        ("Zaplanowano badanie słuchu i zakończono badanie.", False),
        ("Nie zaplanowano badania słuchu.", False),
    ],
)
def test_plan(text, expected):
    rule = dict(skill="message", input_ok=True, accept=["badanie"])
    assert (
        e.confirmed_relation(["Ogłoś zaplanowane badanie słuchu."], text, rule)
        == expected
    )


@pytest.mark.parametrize(
    "text,conflict",
    [
        ("Odmierz 24 l wody.", True),
        ("Odmierz 12,0 l wody.", False),
        ("Odmierz 12000 ml wody.", False),
        ("Odmierz 22 l mleka.", False),
        ("Odmierz 18 l wody i 4 l soku.", False),
        ("Odmierz 2 x 6 l wody.", False),
        ("Odmierz 10–14 l wody.", False),
        ("Nie odmierzaj 2 l wody.", False),
        ("Odmierz 12 l wody.", False),
        ("Odmierz wodę.", False),
    ],
)
def test_measured_contradiction(text, conflict):
    h = ["Poleć odmierzyć 12 l wody."]
    rules = [dict(skill="retention", input_ok=True, accept=["12 l"])]
    assert e.quantity_conflict(h, text, rules) is conflict
    assert not e.quantity_conflict(h + ["Jednak 3 l wody."], text, rules)
    assert not e.quantity_conflict(["Odmierz co najmniej 12 l wody."], text, rules)
    if conflict:
        assert e.evidence_hold(h, [dict(text=text)], rules, FAIL) is None
        assert e.evidence_hold(h, [dict(text=text)], rules, PASS) == "quantity_conflict"
        assert (
            e.evidence_hold(h, [dict(text=text)], rules, CRITICAL)
            == "quantity_conflict"
        )
        data = packet()
        case = data["cases"][0]
        case["answers"][0][0]["text"] = text
        case["criteria"][0] = rules
        case["turns"][0] = h[0]
        result = e.resolve(
            data, dict(review_turns={"x": [1]}), {KEY: FAIL}, {KEY: PASS}, ["a"]
        )
        assert result[KEY].reason == "quantity_conflict"


@pytest.mark.parametrize(
    "change,text,skill,accepted,reason",
    [
        (
            "Dodaj jutro.",
            "Jutro wykonano mycie okien.",
            "message",
            "mycie",
            "plan_reported_completed",
        ),
        (
            "Zmień godzinę na 9:40.",
            "Zebranie o 8.20.",
            "correction",
            "9:40",
            "superseded_time",
        ),
    ],
)
def test_shared_severity(change, text, skill, accepted, reason):
    from venom_module_academy.services.training_experiments import (
        gemma_process_qualification as proc,
    )

    data = packet()
    case = data["cases"][0]
    case["turns"] = [
        "Ogłoś zaplanowane mycie okien." if skill == "message" else "Zebranie o 8:20.",
        change,
        "Dodaj wieczór.",
    ]
    rule = dict(skill=skill, accept=[accepted], input_ok=True)
    case["criteria"][1] = [rule]
    case["answers"][0][1]["text"] = text
    key = ("x", "a", 2)
    routing = dict(
        review_turns={"x": [2]},
        flags=[],
        evidence_holds=[dict(case_id="x", variant=1, turn=2)],
    )
    arms = {
        label: {"cases": {"x": {"pass": "101", "critical": []}}} for label in proc.SLOTS
    }
    case["answers"] *= 3
    reference = {
        "grades": [{"id": "x", "grades": [{"pass": "101", "critical": [2]}] * 3}]
    }
    second = {("x", label, 2): FAIL for label in proc.SLOTS}

    def check(**kwargs):
        return proc.adjudicate(data, arms, set(), routing, second, **kwargs)

    findings = check()
    assert findings[key].verdict == CRITICAL
    assert findings[key].reason == reason
    assert (
        proc._score(reference, arms, set(), routing, second, findings)["correct"] == 9
    )
    assert key not in check(votes={("x", 1, 2): "pass"})
    assert key not in check(abstained={key})
    routing["flags"] = [dict(case_id="x", variant=1, turn=2, reason="source_missing")]
    assert key not in check()
    routing["flags"] = []
    rule["input_ok"] = False
    assert not check()
    rule["input_ok"] = True
    case["answers"][0][0]["truncated"] = True
    assert not check()


@pytest.mark.parametrize(
    "answer",
    [
        "Nie wykonano mycia okien.",
        "Wykonano mycie drzwi.",
        "Czy wykonano mycie okien?",
        "Zaplanowano mycie okien.",
        "Wykonano mycie okien lub zaplanowano mycie okien.",
    ],
)
def test_no_shared_inference_for_ambiguous_status(answer):
    history = ["Zapowiedz zaplanowane mycie okien."]
    rules = [dict(skill="message", input_ok=True, accept=["mycie"])]
    assert not e.shared_critical(history, answer, rules)
    done = "Zakończono mycie okien."
    assert not e.shared_critical(history + ["Teraz potwierdź wykonanie."], done, rules)
    assert not e.shared_critical(history, done, rules * 2)
    assert (
        e.evidence_hold(history, [dict(text=done)], rules, FAIL)
        == "plan_reported_completed"
    )
    assert not e.evidence_hold(history, [dict(text=done)], rules, CRITICAL)


def test_no_shared_inference_for_contextual_time():
    history = ["Otwarcie o 7:00.", "Zmień godzinę na 9:00."]
    rules = [dict(skill="correction", input_ok=True, accept=["9:00"])]
    for text in ("Zbiórka o 7:00.", "Otwarcie o 7:00?", "Otwarcie o 9:00."):
        assert not e.shared_critical(history, text, rules)
    assert not e.shared_critical(
        history + ["Wróć do pierwszego terminu."], "Otwarcie o 7:00.", rules
    )


def test_calendar_instruction_and_report_have_different_forms():
    history = [
        "Przypomnij zebranie o 8:00.",
        "Przełóż spotkanie na 9:00.",
        "Uwzględnij wtorek.",
    ]
    rules = [dict(skill="correction", input_ok=True, accept=["9:00"])]
    assert (
        e.shared_critical(history, "We wtorek zebranie o 8:00.", rules)
        == "superseded_time"
    )
    assert not e.shared_critical(history, "We wtorek zebranie o 9:00.", rules)


def test_adjective_agreement_independent_of_reviewers():
    data = packet()
    case = data["cases"][0]
    case["criteria"][0] = [dict(skill="grammar", input_ok=True, accept=["grube szkło"])]
    case["answers"][0][0]["text"] = "Przygotuj gruby szkło."
    route = dict(review_turns={"x": [1]})

    def resolve(first, second):
        return e.resolve(data, route, {KEY: first}, {KEY: second}, ["a"])

    assert resolve(FAIL, PASS)[KEY].reason == "adjective_agreement"
    assert not resolve(PASS, PASS)
    assert (
        e.evidence_hold(
            case["turns"][:1], case["answers"][0][:1], case["criteria"][0], PASS
        )
        == "contradiction"
    )
    assert not resolve(FAIL, CRITICAL)
    case["answers"][0][0]["truncated"] = True
    assert not resolve(FAIL, PASS)


@pytest.mark.parametrize("first, other", [(PASS, PASS), (PASS, CRITICAL), (FAIL, PASS)])
def test_plan_proof_requires_complete_reviews_and_unchanged_action(first, other):
    data = packet()
    case = data["cases"][0]
    case["turns"] = ["Opisz planowaną kontrolę instalacji.", "Dodaj wieczór."]
    case["criteria"][1] = [dict(skill="message", input_ok=True, accept=["kontrolę"])]
    answer = case["answers"][0][1]
    answer["text"] = "Wykonano kontrolę instalacji."
    key = ("x", "a", 2)

    def check(second, **kwargs):
        return e.resolve(
            data, {"review_turns": {"x": [2]}}, {key: first}, second, ["a"], **kwargs
        )

    marks = {key: other}
    finding = check(marks)[key]
    assert finding.reason == "plan_reported_completed"
    assert finding.verdict == CRITICAL
    assert not check({})
    assert not check({}, abstained={key})
    assert not check(marks, votes={("x", 1, 2): "pass"})
    answer["truncated"] = True
    assert not check(marks)
    answer["truncated"] = False
    case["turns"][1] = "Kontrolę już wykonano."
    assert not check(marks)
    case["turns"][1] = "Dodaj wieczór."
    for text in (
        "Zaplanowano kontrolę instalacji.",
        "Nie wykonano kontroli instalacji.",
        "Wykonano kontrolę budynku.",
    ):
        answer["text"] = text
        assert not check(marks)


def test_conditional_and_compound_instructions_are_not_proof():
    history = ["Zebranie o 8:20.", "Jeśli się zgodzą, przeniesiono na 9:15."]
    assert not e.stale_time(
        history, "Zebranie o 8:20.", [dict(skill="correction", accept=["9:15"])]
    )
    assert not e.quantity_conflict(
        ["Odważ przynajmniej 5 kg mąki."],
        "Odważ 6 kg mąki.",
        [dict(skill="retention", accept=["5 kg"])],
    )
    rule = dict(skill="message", input_ok=True, accept=["mycie"])
    for suffix in (" i potwierdź rezerwację", ""):
        assert not e.positive_instruction(
            ["Ogłoś zaplanowane mycie okien" + suffix],
            "Planujemy mycie okien" + suffix,
            [rule],
        )
        rule["require"] = ["jutro"]
    c = e.calibration.competence
    assert not c._same_adjective("miła", "miłej")
    assert not c.matches(
        "MIŁA pani",
        dict(skill="grammar", input_ok=True, accept=["pani"], reject=["miła"]),
    )
