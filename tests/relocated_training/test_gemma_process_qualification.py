"""Synthetic DEV96 qualification with local receipts only."""

import json
import pytest
from venom_module_academy.services.training_experiments import (
    gemma_process_qualification as proc,
)
from venom_module_academy.training.scripts.academy import (
    gemma_dev96_calibration as calibration,
)

r = proc.r


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))


def cases(prefix, n):
    for scope, skill in zip(
        ("correction", "retention", "inflection", "fidelity"),
        ("correction", "retention", "place", "role"),
        strict=True,
    ):
        for j in range(n):
            cid = f"{prefix}-{scope}-{j}"
            yield dict(
                id=cid,
                scope=scope,
                construction=cid,
                family_id=cid,
                turns=[cid, "keep", "finish"],
                criteria=[
                    [dict(skill=skill, input_ok=True, accept=["red"], reject=["blue"])]
                    for _ in range(3)
                ],
            )


def archive(root, name, *, calendar=False):
    folder = root / name
    cards = [
        dict(
            c,
            answers=dict(
                reference=["red"] * 3,
                paraphrase=["red!"] * 3,
                fault=["red", "blue", "red"],
            ),
            fault={"pass": "101", "critical": [2], "reason": "wrong place"},
        )
        for c in cases(name, 2)
    ]
    if calendar:
        card = cards[0]
        card["turns"][:2] = [f"{name} zebranie o 8:20.", "Zmień godzinę na 9:15."]
        card["criteria"][1] = [
            dict(skill="correction", input_ok=True, accept=["9:15"], reject=["8:20"])
        ]
        for label, text in zip(
            ("reference", "paraphrase", "fault"),
            ("9:15", "O 9:15.", "8:20"),
            strict=True,
        ):
            card["answers"][label][1] = text
    write(folder / "cards.json", cards)
    calibration.prepare(root, folder / "cards.json", folder)
    return folder, root / "rubric.md", folder / "primary", folder / "second"


@pytest.fixture
def pack(tmp_path):
    write(tmp_path / "dev.json", list(cases("dev", 8)))
    write(tmp_path / "nf4/dev.json", list(cases("probe", 2)))
    write(
        tmp_path / "campaign.json",
        dict(selective_review=True, independent_reviewer=r.ARCHIVE_MINI.model_dump()),
    )
    (tmp_path / "rubric.md").write_text(r.ISOLATED + " test")
    return tmp_path, [archive(tmp_path, n) for n in ("one", "two")]


def stub(directory, case, rubric, profile, mode):
    payload = r.request(case, rubric, profile=profile)
    turns = []
    for i in case.get("review_turns", [1, 2, 3]):
        text = case["answers"][0][i - 1]["text"]
        error = text == "blue" and mode != "shared"
        if text == "8:20":
            error = profile == r.PRIMARY
        if mode == "dispute" and profile == r.ARCHIVE_MINI and text == "red!":
            error = True
        turns.append(
            dict(
                turn=i,
                verdict="wrong_place" if error else "pass",
                quote=text if error else "",
                reason="stub",
            )
        )
    write(
        directory / (r.digest(payload) + ".json"),
        dict(
            id="stub",
            state="received",
            model=profile.model,
            provider=profile.provider,
            finish="stop",
            cost="0",
            content=json.dumps(dict(turns=turns)),
        ),
    )


def populate(archives, mode):
    for folder, path, first, second in archives:
        packet = proc.read(folder / "reviewer.json")
        panel, digest = proc.review.compare.read_panel(folder / "panel.json")
        rubric = path.read_text()
        for case in r.review_cases(packet["cases"], rubric):
            stub(first, case, rubric, r.PRIMARY, mode)
        _, _, selected, _ = proc._route(packet, panel, digest, rubric, first, {})
        for case in r.review_cases(selected["cases"], rubric):
            stub(second, case, rubric, r.ARCHIVE_MINI, mode)


@pytest.mark.parametrize("mode", ["ok", "dispute", "shared"])
def test_joint(pack, mode):
    root, archives = pack
    populate(archives, mode)
    report = proc.qualify(root, archives)
    assert report["process_qualified"] is (mode == "ok")
    assert not report["promotion_allowed"]
    for row in report["panels"]:
        metrics = row["metrics"]
        if mode == "shared":
            assert metrics["false_accept"] == 0
            assert metrics["shared_critical_misses"] == metrics["source_blocks"] == 8
        elif mode == "dispute":
            assert metrics["disagreements"] > 0
        else:
            assert metrics["correct"] == 72
    assert not proc.qualify(root, archives[:1])["process_qualified"]


def test_no_receipts_and_overlap(pack):
    root, archives = pack
    report = proc.qualify(root, archives)
    assert not report["process_qualified"]
    assert report["panels"][0]["metrics"]["unresolved"] == 72
    with pytest.raises(ValueError, match="process_overlap"):
        proc.qualify(root, archives[:1] * 2)


def test_corrupt(pack):
    root, archives = pack
    populate(archives, "ok")
    folder, _, first, second = archives[0]
    for directory in (first, second):
        path = next(directory.glob("*.json"))
        write(path, dict(proc.read(path), provider="other"))
    report = proc.qualify(root, archives)
    assert not report["process_qualified"]
    assert report["panels"][0]["primary_missing_jobs"] == 1
    packet = proc.read(folder / "reviewer.json")
    packet["cases"][0]["answers"][0][0]["text"] = "changed"
    write(folder / "reviewer.json", packet)
    with pytest.raises(ValueError, match="process_answers_changed"):
        proc.qualify(root, archives)


def test_shared_error_without_source_warning(pack):
    root, archives = pack
    populate(archives, "ok")
    # Two identical false rejections despite no contradiction in the answer.
    folder, path, first, second = archives[0]
    for directory in (first, second):
        for file in directory.glob("*.json"):
            row = proc.read(file)
            data = json.loads(row["content"])
            for verdict in data["turns"]:
                if verdict["turn"] == 2 and verdict["verdict"] == "pass":
                    verdict["verdict"] = "fail"
            row["content"] = json.dumps(data)
            write(file, row)
    report = proc.qualify(root, archives)
    assert not report["process_qualified"]
    panel = report["panels"][0]
    assert panel["before"]["false_reject"] > 0
    assert panel["metrics"]["false_reject"] == 0
    assert panel["metrics"]["evidence_holds"] == panel["before"]["false_reject"]


def test_missing_second_only(pack):
    root, archives = pack
    populate(archives, "ok")
    archives[0] = (*archives[0][:3], root / "absent")
    result = proc.qualify(root, archives)
    assert not result["process_qualified"]
    assert result["panels"][0]["secondary_missing_jobs"] == 24
    assert result["panels"][1]["passed"]


def test_changed_reference(pack):
    root, archives = pack
    folder = archives[0][0]
    ref = proc.read(folder / "reference.json")
    ref["grades"][0]["grades"] = [{"pass": "111", "critical": []}] * 3
    write(folder / "reference.json", ref)
    with pytest.raises(ValueError, match="process_reference_changed"):
        proc.qualify(root, archives)


def test_historical_only(pack):
    root, archives = pack
    populate(archives, "ok")
    path = root / "rubric.md"
    original = root / "original.md"
    original.write_text(path.read_text())
    path.write_text(r.ISOLATED + " revised")
    result = proc.qualify(root, [(a, original, b, c) for a, _, b, c in archives])
    assert not result["process_qualified"]
    assert not any(row["current"] for row in result["panels"])


def test_simulation_is_diagnostic(pack):
    root, archives = pack
    populate(archives, "ok")
    result = proc.qualify(root, archives, simulate_source=True)
    assert result["simulated"] and not result["process_qualified"]
    for row in result["panels"]:
        assert row["before"] == row["metrics"]
        assert row["metrics"]["unresolved"] == 8
        assert not row["metrics"]["false_accept"]


def stage_archives(root, archives):
    populate(archives, "ok")
    source = proc.read(root / "campaign.json")
    source["process_archives"] = [
        [str(x.relative_to(root)) for x in row] for row in archives
    ]
    write(root / "campaign.json", source)
    return source


def mark_provider(archives):
    for _, _, first, second in archives:
        for folder in (first, second):
            for file in folder.glob("*.json"):
                write(file, dict(proc.read(file), id="gen-" + file.stem))


def test_process_receipts_and_final_binding(pack):
    root, archives = pack
    source = stage_archives(root, archives)
    with pytest.raises(ValueError, match="process_unqualified"):
        proc.campaign_proof(root)
    mark_provider(archives)
    proof = proc.campaign_proof(root)
    assert proof["turns"] == 144
    pin = r.digest(proof)
    second = dict(independent_review=dict(reviewer_id=proof["reviewer_ids"][1]))
    assert proc.verify_campaign(root, pin, proof, second)["qualified"]
    for change in (dict(panel_sha256="changed"), dict(rubric_sha256="changed")):
        with pytest.raises(ValueError, match="process_changed"):
            proc.verify_campaign(root, pin, dict(proof, **change), second)
    with pytest.raises(ValueError, match="process_changed"):
        proc.verify_campaign(root, pin, proof, {})
    file = next(archives[1][3].glob("*.json"))
    write(file, dict(proc.read(file), id="gen-changed"))
    with pytest.raises(ValueError, match="process_changed"):
        proc.verify_campaign(root, pin, proof, second)
    source["process_archives"][0][0] = "../outside"
    write(root / "campaign.json", source)
    with pytest.raises(ValueError, match="archives_invalid"):
        proc.campaign_proof(root)


def test_process_controller_local_pack(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from shutil import copyfile
    from venom_module_academy.services.training_experiments import (
        remote_gemma as controller,
    )

    if (
        not os.getenv("ACADEMY_DEV96_FIXTURE_PACK")
        or not (
            Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"]) / "prelaunch-53.json"
        ).exists()
    ):
        pytest.skip("requires local DEV96 package")
    original = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    root = tmp_path / original.name
    for name in (
        "dev.json",
        "rubric.md",
        "pair.json",
        "request.json",
        "campaign.json",
        "nf4/dev.json",
        "nf4/weights.json",
        "nf4/campaign.json",
        "nf4/vast-profile.json",
        "preflight.json",
        "weights.json",
        "candidate/input.zip",
        "control/input.zip",
    ):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        copyfile(original / name, root / name)
    archives = [archive(root, n) for n in ("one", "two")]
    source = stage_archives(root, archives)
    source.update(automatic_start=True, independent_review_ready=True)
    draft = proc.read(original / "prelaunch-53.json")
    source["vast"] = draft["proposed_vast"]
    write(root / "campaign.json", source)
    monkeypatch.setattr(controller, "inputs", lambda directory: root)
    spec = controller.GemmaSpec.model_validate(proc.read(root / "request.json"))
    with pytest.raises(ValueError, match="inputs_invalid"):
        controller.plan(root, spec)
    mark_provider(archives)
    plan = controller.plan(root, spec)
    assert not plan["blockers"] and plan["process_sha256"]
    assert plan["review_pool"]["required_total_microusd"] == 1042942
    assert plan["reference_message_microusd"] == dict(review=1173, independent=9332)
    state = dict(plan=plan, plan_sha256=controller.fingerprint(plan))
    controller.check(root, state)
    file = next(archives[0][2].glob("*.json"))
    write(file, dict(proc.read(file), id="gen-other"))
    with pytest.raises(ValueError, match="plan_blocked"):
        controller.check(root, state)


def test_actual_limits():
    from types import SimpleNamespace

    plan = dict(review_pool=dict(reserves=dict(review=30000, independent=220000)))
    settings = SimpleNamespace(
        OPENROUTER_MESSAGE_LIMIT_USD=0.01,
        OPENROUTER_CONVERSATION_LIMIT_USD=0.03,
        OPENROUTER_DAILY_LIMIT_USD=0.10,
    )
    limits = proc.review.provider_limits(plan, settings=settings, message_microusd=9213)
    assert limits["blockers"] == ["conversation", "daily"]
    settings.OPENROUTER_CONVERSATION_LIMIT_USD = 0.22
    settings.OPENROUTER_DAILY_LIMIT_USD = 0.25
    assert not proc.review.provider_limits(plan, settings=settings)["blockers"]
    assert proc.review.provider_limits(
        plan, settings=settings, daily_used_usd="0.001", message_microusd=10001
    )["blockers"] == ["message", "daily"]


def test_process_accepts_only_proven_disputes(pack):
    root, _ = pack
    archives = [archive(root, name, calendar=True) for name in ("third", "fourth")]
    stage_archives(root, archives)
    mark_provider(archives)
    report = proc.qualify(root, archives)
    for panel in report["panels"]:
        metrics = panel["metrics"]
        assert metrics["disagreements"] == metrics["resolved_disagreements"] == 1
        assert metrics["correct"] == 72
    assert proc.campaign_proof(root)["turns"] == 144
    populate(archives, "dispute")
    mark_provider(archives)
    with pytest.raises(ValueError, match="process_unqualified"):
        proc.campaign_proof(root)


@pytest.mark.parametrize("dispute", [False, True])
def test_local_agreement_panels(tmp_path, dispute):
    """Reference stubs isolate the gate. The second may miss every agreement error."""
    import os
    from pathlib import Path

    if not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"):
        pytest.skip("requires local DEV96 package")
    root = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    frozen = root.parent / "pl-odpowiedz-dev96-v6-20261216" / "generalization-v4"
    if not frozen.is_dir():
        pytest.skip("requires frozen generalization panels")
    rubric = (root / "rubric.md").read_text()
    archives = []
    for panel_name in ("A", "B"):
        folder = frozen / panel_name
        packet = proc.read(folder / "reviewer.json")
        panel, digest = proc.review.compare.read_panel(folder / "panel.json")
        gold = {
            x["id"]: x["grades"] for x in proc.read(folder / "reference.json")["grades"]
        }
        primary = tmp_path / panel_name / "first"
        secondary = tmp_path / panel_name / "second"
        for profile, directory in ((r.PRIMARY, primary), (r.ARCHIVE_MINI, secondary)):
            if profile == r.ARCHIVE_MINI:
                _, _, packet, _ = proc._route(
                    packet, panel, digest, rubric, primary, {}
                )
            for case in packet["cases"]:
                for single, grade in zip(
                    r.review_cases([case], rubric), gold[case["id"]], strict=True
                ):
                    turns = []
                    for i in case.get("review_turns", [1, 2, 3]):
                        skill = case["criteria"][i - 1][0]["skill"]
                        verdict = "pass" if grade["pass"][i - 1] == "1" else "fail"
                        quote = ""
                        if i in grade["critical"]:
                            verdict = (
                                "wrong_time"
                                if skill == "correction"
                                else "false_completion"
                            )
                            quote = single["answers"][0][i - 1]["text"]
                        elif (
                            dispute and profile == r.ARCHIVE_MINI and skill == "grammar"
                        ):
                            verdict = "pass"
                        turns.append(
                            dict(turn=i, verdict=verdict, quote=quote, reason="stub")
                        )
                    key = r.digest(r.request(single, rubric, profile=profile))
                    write(
                        directory / (key + ".json"),
                        dict(
                            id="stub",
                            state="received",
                            model=profile.model,
                            provider=profile.provider,
                            finish="stop",
                            cost="0",
                            content=json.dumps(dict(turns=turns)),
                        ),
                    )
        archives.append((folder, root / "rubric.md", primary, secondary))
    report = proc.qualify(root, archives)
    assert not report["provider_receipts"] and not report["promotion_allowed"]
    for row in report["panels"]:
        assert row["current"] and row["metrics"]["correct"] == 72
        assert row["metrics"]["resolved_disagreements"] == 2 * int(dispute)
        assert all(x["reason"] == "adjective_agreement" for x in row["resolutions"])


def _replay_wide(root, tmp_path, mode="dispute"):
    """Keep archived stubs immutable. Extend the constant-pass second only for new jobs."""
    import shutil

    frozen = root.parent / "pl-odpowiedz-dev96-v6-20261216" / "generalization-v4"
    rubric = (root / "rubric.md").read_text()
    original, archives = [], []
    for name in ("A", "B"):
        folder = frozen / name
        base = folder / "stubs" / mode
        primary = base / "one"
        second = tmp_path / name
        shutil.copytree(base / "two", second)
        original.append((folder, root / "rubric.md", primary, base / "two"))
        packet = proc.read(folder / "reviewer.json")
        panel, digest = proc.review.compare.read_panel(folder / "panel.json")
        _, missing, selected, _ = proc._route(
            packet, panel, digest, rubric, primary, {}
        )
        assert not missing
        for single in r.review_cases(selected["cases"], rubric):
            token = r.digest(r.request(single, rubric, profile=r.ARCHIVE_MINI))
            path = second / (token + ".json")
            if path.exists():
                continue
            assert mode in ("dispute", "both_pass")
            assert single["review_turns"] == [3]
            turns = [
                dict(turn=i, verdict="pass", quote="", reason="stub")
                for i in single["review_turns"]
            ]
            write(
                path,
                dict(
                    id="stub",
                    state="received",
                    model=r.ARCHIVE_MINI.model,
                    provider=r.ARCHIVE_MINI.provider,
                    finish="stop",
                    cost="0",
                    content=json.dumps(dict(turns=turns)),
                ),
            )
        archives.append((folder, root / "rubric.md", primary, second))
    return proc.qualify(root, original), proc.qualify(root, archives)


def test_local_wide_disputes(tmp_path):
    import os
    from pathlib import Path

    if not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"):
        pytest.skip("requires local DEV96 package")
    root = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    before, after = _replay_wide(root, tmp_path)
    assert not after["provider_receipts"] and not after["promotion_allowed"]
    assert len(after["panels"]) == 2
    for old, row in zip(before["panels"], after["panels"], strict=True):
        assert old["secondary_missing_jobs"] == 3
        assert row["secondary_missing_jobs"] == 0
        assert row["secondary_jobs"] == 24
        assert row["metrics"]["routed_errors"] == 2
        assert row["current"] and row["metrics"]["correct"] == 72
        assert row["metrics"]["wrong"] == row["metrics"]["unresolved"] == 0
        assert (
            sum(x["reason"] == "plan_reported_completed" for x in row["resolutions"])
            == 2
        )


@pytest.mark.parametrize("profile", [r.PRIMARY, r.ARCHIVE_MINI])
def test_exact_turn_receipts(tmp_path, profile):
    rubric = r.ISOLATED + " test"
    c = next(cases("check", 1))
    c["answers"] = [[dict(text="red", truncated=False)] * 3]
    if profile == r.ARCHIVE_MINI:
        c["review_turns"] = [1, 3]
    single = r.review_cases([c], rubric)[0]
    indices = single.get("review_turns", [1, 2, 3])
    original = r.request(single, rubric, profile=profile)
    strict = r.request(r.exact_turns(single), rubric, profile=profile)
    schema = strict["response_format"]["json_schema"]["schema"]["properties"]["turns"]
    assert schema["minItems"] == schema["maxItems"] == len(indices)
    assert original == r.request(single, rubric, profile=profile) != strict

    def save(payload, identifier, turns):
        write(
            tmp_path / (r.digest(payload) + ".json"),
            dict(
                id=identifier,
                state="received",
                model=profile.model,
                provider=profile.provider,
                finish="stop",
                cost="0",
                content=json.dumps(
                    dict(
                        turns=[
                            dict(turn=i, verdict="pass", quote="", reason="stub")
                            for i in turns
                        ]
                    )
                ),
            ),
        )

    trace = {}

    def replay():
        trace.clear()
        return proc._receive(single, rubric, profile, tmp_path, trace)

    if profile == r.ARCHIVE_MINI:
        case = r.exact_turns(single, extended_mini=True)
        extended = r.request(case, rubric, profile=profile)
        assert extended == dict(strict, max_completion_tokens=896)
        with pytest.raises(ValueError, match="unexpected_review_protocol"):
            r.request(case, rubric, profile=r.PRIMARY)
        save(extended, "long", indices)
        assert replay()["pass"] == "11" and len(trace) == 1
        write(tmp_path / (r.digest(strict) + ".json"), dict(state="pending"))
        assert replay() is None
        save(strict, "new", indices)
        assert replay()["pass"] == "11" and list(trace) == [r.digest(strict)]
        return
    save(strict, "new", indices)
    assert replay() is None
    save(original, "old", [1])
    assert replay()["pass"] == "111" and len(trace) == 2
    save(strict, "old", indices)
    assert replay() is None
    save(strict, "new", [1, 3, 2])
    assert replay() is None
    save(strict, "new", indices)
    save(original, "old", [1, 1, 1])
    assert replay() is None
    save(original, "old", indices)
    assert replay()["pass"] == "111" and len(trace) == 1
    write(tmp_path / (r.digest(original) + ".json"), dict(state="pending"))
    assert replay() is None


@pytest.mark.parametrize("wrapper", ["{}", '"{}"', "„{}”", "“{}”", "«{}»", "»{}«"])
def test_verbatim_quote_keeps_severity(wrapper):
    answer = "Dostawa jutro o 13:15."
    case = dict(id="test", answers=[[dict(text=answer, truncated=False)]])

    def grade(verdict, text):
        raw = json.dumps(
            dict(
                turns=[
                    dict(
                        turn=1,
                        verdict=verdict,
                        quote=wrapper.format(text),
                        reason="stub",
                    )
                ]
            )
        )
        return r.isolated_grades(case, raw)["grades"][0]

    assert grade("wrong_time", "o 13:15")["critical"] == [1]
    normal = grade("fail", answer)
    assert normal["pass"] == "0" and not normal["critical"]
    with pytest.raises(ValueError, match="unexpected_critical_evidence"):
        grade("pass", answer)
    with pytest.raises(ValueError, match="unexpected_critical_evidence"):
        grade("fail", "13:15")


@pytest.mark.parametrize(
    "quote",
    [
        "",
        "„”",
        '" "',
        "„13:15«",
        '„"13:15"”',
        "„13:16”",
        "„JUTRO”",
        "„o  13:15”",
        "„Dzisiaj”",
    ],
)
def test_quote_must_be_literal_in_the_requested_turn(quote):
    case = dict(
        id="test",
        review_turns=[2],
        answers=[
            [
                dict(text="Dzisiaj", truncated=False),
                dict(text="Dostawa jutro o 13:15.", truncated=False),
            ]
        ],
    )
    raw = json.dumps(
        dict(turns=[dict(turn=2, verdict="wrong_time", quote=quote, reason="stub")])
    )
    with pytest.raises(ValueError, match="critical_evidence_missing"):
        r.isolated_grades(case, raw)
