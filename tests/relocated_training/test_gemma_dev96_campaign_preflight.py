"""Exercise Academy calibration and campaign review budgets without providers."""

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from venom_module_academy.services.training_experiments import gemma_pair_review
from venom_module_academy.training.scripts.academy import (
    gemma_conversation_compare as compare,
    gemma_dev96_calibration as calibration,
    gemma_execution_plan as planner,
    gemma_remote_review as reviewer,
    gemma_review_qualification as qualification,
)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def synthetic_panel(prefix, per_scope):
    skills = dict(
        correction={"skill": "correction", "accept": ["opis"]},
        retention={"skill": "retention", "accept": ["opis"]},
        inflection={"skill": "place", "accept": ["opis"]},
        fidelity={"skill": "literal", "sentence": "Opis."},
    )
    cases = []
    for scope, rule in skills.items():
        for index in range(per_scope):
            family = f"{prefix}-{scope}-{index}"
            cases.append(
                {
                    "id": family,
                    "family_id": family,
                    "construction": family,
                    "scope": scope,
                    "turns": [f"{family} pytanie {i}" for i in range(3)],
                    "expected": ["Opis."] * 3,
                    "criteria": [[{**rule, "input_ok": True}]] * 3,
                }
            )
    return cases


@pytest.fixture
def pack(tmp_path, monkeypatch):
    root = tmp_path / "pack"
    target = write(root / "dev.json", synthetic_panel("dev", 8))
    _, panel_sha = compare.read_panel(target)
    write(root / "nf4" / "dev.json", synthetic_panel("probe", 2))
    rubric = root / "rubric.md"
    rubric.write_text("Zasady oceny zakresu DEV96.\n", encoding="utf-8")
    cards = []
    for index, case in enumerate(synthetic_panel("kal", 2)):
        cards.append(
            {
                **case,
                "answers": {
                    "reference": ["Pierwsza.", "Druga.", "Trzecia."],
                    "paraphrase": [
                        "Pierwsza odpowiedź.",
                        "Druga odpowiedź.",
                        "Trzecia odpowiedź.",
                    ],
                    "fault": ["Pierwsza.", "Błąd.", "Trzecia."],
                },
                "fault": {
                    "pass": "101",
                    "critical": [2] if index == 0 else [],
                    "reason": "Błąd.",
                },
            }
        )
    write(root / "calibration-cards.json", cards)
    write(
        root / "nf4" / "campaign.json",
        {
            "limits_microusd": {
                "per_review": 25000,
                "reviews": 50000,
                "hourly": 800000,
                "lease": 1000000,
            }
        },
    )
    model = {"model": "google/gemma-4-12B-it", "revision": "a" * 40}
    weights = {**model, "files": {"model.safetensors": {"bytes": 23_951_734_406}}}
    exposure = {arm: {"updates": 48} for arm in ("control", "candidate")}
    pair = write(
        root / "pair.json",
        {
            "model": model,
            "focus": "dev96",
            "exposure": exposure,
            "panel_sha256": {"dev": panel_sha},
            "competence": {"max_microusd": 1_050_000},
        },
    )
    write(root / "weights.json", weights)
    bundles = {}
    for arm, length in (("control", 531584), ("candidate", 556494)):
        bundle = root / arm / "input.zip"
        bundle.parent.mkdir()
        bundle.write_bytes(b"x" * length)
        bundles[arm] = {
            "bytes": length,
            "sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
        }
    write(
        root / "preflight.json",
        {
            "exposure": exposure,
            "dev_sha256": panel_sha,
            "nf4_manifest_sha256": "a" * 64,
            "pair_sha256": hashlib.sha256(pair.read_bytes()).hexdigest(),
            "bundles": bundles,
        },
    )
    from venom_module_academy.training.scripts.academy import gemma_vast_baseline

    monkeypatch.setattr(
        gemma_vast_baseline,
        "prepare",
        lambda *args: (synthetic_panel("probe", 2), {"weights": weights}),
    )
    return root


def setup_provider(monkeypatch, root, profile, grades, *, charge="0.00055", duration=5):
    timing = {"seconds": 0, "calls": 0}
    monkeypatch.setattr(reviewer, "_credential", lambda: "offline-fixture")
    monkeypatch.setattr(reviewer, "_client", lambda *args: object())
    monkeypatch.setattr(reviewer, "_ledger_root", lambda: root / "review-ledger")
    monkeypatch.setattr(
        reviewer.runtime,
        "SETTINGS",
        SimpleNamespace(OPENROUTER_CONVERSATION_LIMIT_USD=0.025),
    )

    def submit(client, payload, receipt, cap, *, persist, unknown, before_post):
        pending = dict(state="pending", reserved=str(cap))
        persist(pending)
        reviewer.atomic_json(receipt, pending)
        before_post()
        token = reviewer.digest(payload)
        timing["calls"] += 1
        timing["seconds"] += duration
        row = {
            "state": "received",
            "model": profile.model,
            "provider": profile.provider,
            "id": f"stub-{token}",
            "finish": "stop",
            "content": json.dumps(
                {
                    "grades": [
                        {
                            "marks": item["pass"],
                            "critical": item["critical"],
                            "reason": "Oznaczenie zaślepki.",
                            "unresolved": False,
                        }
                        for item in grades[token]
                    ]
                }
            ),
            "cost": str(cap) if charge is None else charge,
        }
        persist(row)
        return row

    monkeypatch.setattr(reviewer, "fetch", submit)
    return timing


def _calibrate(pack, root, monkeypatch, *, shift=False):
    prepared = root / "calibration"
    cards = pack / "calibration-cards.json"
    initial = calibration.prepare(pack, cards, prepared)
    packet = compare.read(prepared / "reviewer.json")
    reference = compare.read(prepared / "reference.json")
    rubric = (pack / "rubric.md").read_text(encoding="utf-8")
    gold = {
        reviewer.digest(reviewer.request(case, rubric)): row["grades"]
        for case, row in zip(packet["cases"], reference["grades"], strict=True)
    }
    if shift:
        # Keep the conversation failed and its critical status. Move only the turn.
        grade = next(
            g
            for grades in gold.values()
            for g in grades
            if g["pass"] == "101" and not g["critical"]
        )
        grade["pass"] = "110"
    receipts = root / "calibration-receipts-stub"
    timing = setup_provider(monkeypatch, root, reviewer.PRIMARY, gold)
    reviewer.run(packet, rubric, receipts, Decimal("0.025"))
    reviewer.run(packet, rubric, receipts, Decimal("0.025"))
    assert timing["calls"] == 8
    registered, report = calibration.register(pack, cards, prepared, receipts)
    assert report["qualified"] is not shift
    assert report["turn_agreement"]["matched"] == (70 if shift else 72)
    assert Decimal(initial["reservation_usd"]) < Decimal("0.025")
    assert report["observed_cost_usd"] == "0.00440"
    return registered, report


def test_calibrates_exact_turns_and_enforces_rubric_hash(pack, tmp_path, monkeypatch):
    registered, _ = _calibrate(pack, tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="review_qualification_rubric_differs"):
        qualification.verify(registered, {"rubric_sha256": "e" * 64}, exact_turns=True)


def test_replays_only_exact_valid_receipts_and_reports_gaps(
    pack, tmp_path, monkeypatch
):
    _calibrate(pack, tmp_path, monkeypatch, shift=True)
    prepared = tmp_path / "calibration"
    archive = tmp_path / "calibration-receipts-stub"
    cards = pack / "calibration-cards.json"

    def forbid_calls(*args, **kwargs):
        pytest.fail("Archive replay attempted to use a provider")

    monkeypatch.setattr(reviewer, "_credential", forbid_calls)
    monkeypatch.setattr(reviewer, "run", forbid_calls)
    complete = calibration.replay(pack, cards, prepared, [archive])
    assert complete["requests_by_status"] == {"agrees": 7, "disagrees": 1}
    assert (
        complete["turn_agreement"]["matched"],
        complete["turn_agreement"]["turns"],
    ) == (70, 72)
    assert complete["promotion_allowed"] is False
    assert complete["new_cost_usd"] == "0"

    good = [job for job in complete["requests"] if job["status"] == "agrees"]
    invalid, missing, conflict = [
        archive / f"{job['request_sha256']}.json" for job in good[:3]
    ]
    write(invalid, {**compare.read(invalid), "finish": "length"})
    missing.unlink()
    alternate = compare.read(conflict)
    body = json.loads(alternate["content"])
    grade = next(item for item in body["grades"] if item["marks"] == "111")
    grade["marks"] = "110"
    alternate["content"] = json.dumps(body)
    second = tmp_path / "second"
    write(second / conflict.name, alternate)
    partial = calibration.replay(pack, cards, prepared, [archive, second])
    assert partial["requests_by_status"] == {
        "agrees": 4,
        "disagrees": 1,
        "invalid": 1,
        "missing": 1,
        "conflict": 1,
    }
    assert partial["turn_agreement"]["turns"] == 45
    packet = partial["arbitration"]
    assert len(packet["items"]) == 29
    for item in packet["items"]:
        assert len(item["turns"]) == len(item["answers"]) == item["turn"]
        assert set(item) == {"id", "turn", "turns", "answers", "criteria"}
    first = packet["items"][0]
    decision = {
        "id": first["id"],
        "grade": {
            "turn": first["turn"],
            "verdict": "fail",
            "quote": "",
            "reason": "Evidence",
        },
    }
    evidence = {"packet_sha256": reviewer.digest(packet), "decisions": [decision]}
    result = calibration.reconcile(packet, evidence)
    assert len(result["pending"]) == 28
    assert not result["promotion_allowed"]
    with pytest.raises(ValueError, match="packet_changed"):
        calibration.reconcile(dict(packet, rubric="other"), evidence)
    with pytest.raises(ValueError, match="invalid_arbitration"):
        calibration.reconcile(packet, dict(evidence, decisions=[decision, decision]))
    first["criteria"] = [{"skill": "literal", "sentence": "Missing."}]
    decision["grade"]["verdict"] = "pass"
    with pytest.raises(ValueError, match="literal_violation"):
        calibration.reconcile(
            packet, dict(evidence, packet_sha256=reviewer.digest(packet))
        )


def test_calibration_sends_dev96_inputs_without_reference(pack, tmp_path):
    cards = pack / "calibration-cards.json"
    prepared = tmp_path / "prepared"
    rows = compare.read(cards)
    calibration.prepare(pack, cards, prepared)
    packet = compare.read(prepared / "reviewer.json")
    for card, case in zip(rows, packet["cases"], strict=True):
        assert reviewer.case_inputs(case) == reviewer.case_inputs(card)
        assert set(case) == {"id", "family_id", "turns", "criteria", "answers"}
        payload = reviewer.request(case, "rubric")
        data = json.loads(payload["messages"][1]["content"])
        assert data["criteria"] == card["criteria"]
        assert set(data) == {"turns", "criteria", "answers"}
    rows[0]["criteria"][0][0]["accept"] = ["changed"]
    write(cards, rows)
    with pytest.raises(ValueError, match="qualification_dev96_prepared_inputs_changed"):
        calibration.prepare(pack, cards, prepared)
    rows[0].pop("criteria")
    write(cards, rows)
    with pytest.raises(ValueError, match="qualification_dev96_incomplete_criteria"):
        calibration.prepare(pack, cards, prepared)


def test_calibration_rejects_misplaced_noncritical_error(pack, tmp_path, monkeypatch):
    registered, report = _calibrate(pack, tmp_path, monkeypatch, shift=True)
    assert registered["assessment"]["qualified"]
    assert report["reasons"] == ["qualification_turn_disagreement"]


def _review_budget(
    pack, tmp_path, monkeypatch, *, name, profile, charge, duration, error=None
):
    cases, _ = compare.read_panel(pack / "dev.json")
    rubric_file = pack / "rubric.md"
    rubric = rubric_file.read_text(encoding="utf-8")
    grades = [
        {"pass": "110", "critical": [3]},
        {"pass": "111", "critical": []},
        {"pass": "111", "critical": []},
    ]
    packet = {
        "bundle_id": "4" * 64,
        "cases": [
            {
                **case,
                "answers": [
                    [{"text": t, "truncated": False} for t in case["expected"]]
                    for _ in grades
                ],
            }
            for case in cases
        ],
    }
    comparison = {
        "case_families": {case["id"]: case["family_id"] for case in cases},
        "arms": {
            name: {"cases": dict.fromkeys((case["id"] for case in cases), grade)}
            for name, grade in zip(
                ("base", "control", "candidate"), grades, strict=True
            )
        },
    }
    if name == "independent":
        packet = gemma_pair_review.sample(packet, comparison, [cases[0]["family_id"]])
        assert len(packet["cases"]) == 32
    work = tmp_path / name
    file_name = "reviewer.json" if name == "review" else "independent.json"
    write(work / "blind" / file_name, packet)
    payloads = [
        reviewer.request(case, rubric, profile=profile) for case in packet["cases"]
    ]
    timing = setup_provider(
        monkeypatch,
        work,
        profile,
        {reviewer.digest(payload): grades for payload in payloads},
        charge=charge,
        duration=duration,
    )

    def run():
        return gemma_pair_review.run(
            {
                "name": name,
                "reviewer": profile.model_dump(),
                "reviewer_sha256": qualification.reviewer_sha256(profile),
                "rubric_sha256": hashlib.sha256(rubric_file.read_bytes()).hexdigest(),
                "packet_sha256": compare.fingerprint(packet),
                "max_cost_microusd": 25000,
                "deadline_at": 180,
                "operation_id": "stub-review",
            },
            work,
            rubric_file,
            cache_root=work / "cache",
            clock=lambda: timing["seconds"],
        )

    if error:
        with pytest.raises(ValueError, match=error):
            run()
        assert timing["calls"] < 32
        assert not (work / name / "review.json").exists()
        return {**timing, "error": error}
    receipt = run()
    assert timing == {"seconds": 160, "calls": 32}
    assert receipt["cost_microusd"] == 17600
    return {
        **timing,
        "fixture_microusd": receipt["cost_microusd"],
        "reserved_all_usd": str(sum(map(reviewer.reserve, payloads), Decimal(0))),
    }


@pytest.mark.parametrize(
    ("charge", "duration", "error"),
    [
        ("0.00055", 5, None),
        (None, 5, "job_budget"),
        ("0.00055", 7, "campaign_gemma_review_interrupted"),
    ],
)
@pytest.mark.parametrize("name", ["review", "independent"])
def test_review_stops_on_budget_or_deadline(
    pack, tmp_path, monkeypatch, charge, duration, error, name
):
    profile = (
        reviewer.PRIMARY
        if name == "review"
        else reviewer.Reviewer(
            model="fixture/independent", provider="Fixture", route="fixture"
        )
    )
    _review_budget(
        pack,
        tmp_path,
        monkeypatch,
        name=name,
        profile=profile,
        charge=charge,
        duration=duration,
        error=error,
    )


def assumptions(*, fast=False, qualified=True, mbps=200):
    return {
        "max_wall_seconds": 3600,
        "max_vast_seconds": 3600,
        "max_vast_microusd": 1_000_000,
        "max_total_microusd": 1_050_000,
        "review_seconds": 360,
        "review_microusd": 50000,
        "vast": {
            "evidence": "stub",
            "qualified": qualified,
            "startup_seconds": 300,
            "verify_seconds": 150,
            "seconds_per_turn": 3 if fast else 6,
            "seconds_per_update": 8 if fast else 13,
            "collect_seconds": 180,
            "close_seconds": 90,
            "hourly_microusd": 446667,
            "download_mbps": mbps,
            "upload_mbps": 50,
            "transfer_microusd": 126667,
        },
    }


def test_isolated_review_binds_only_own_history_and_receipts(tmp_path, monkeypatch):
    variants = [
        [dict(text=f"{name} {i}", truncated=False) for i in range(3)]
        for name in ("alpha", "beta", "gamma")
    ]
    case = dict(id="example", turns=["one", "two", "three"], answers=variants)
    packet = dict(bundle_id="a" * 64, cases=[case])
    rubric = tmp_path / "rubric.md"
    rubric.write_text(reviewer.ISOLATED + "\npolicy")
    receipts = tmp_path / "receipts"
    setup_provider(monkeypatch, tmp_path, reviewer.ECONOMY, {})
    calls = []

    def submit(client, payload, receipt, cap, *, persist, unknown, before_post):
        pending = dict(state="pending", reserved=str(cap))
        persist(pending)
        reviewer.atomic_json(receipt, pending)
        before_post()
        answers = json.loads(payload["messages"][1]["content"])["answers"]
        assert answers == [variants[len(calls)]]
        assert payload["provider"]["only"] == ["darkbloom/int4"]
        assert cap < Decimal("0.00026")
        calls.append(payload)
        grades = [
            dict(turn=i, verdict="pass", quote="", reason="") for i in range(1, 4)
        ]
        if len(calls) == 2:
            grades[1].update(
                verdict="wrong_place", quote="beta 1", reason="sprzeczne miejsce"
            )
        row = dict(
            state="received",
            model=reviewer.ECONOMY.model,
            provider="Darkbloom",
            id=str(len(calls)),
            finish="stop",
            content=json.dumps(dict(turns=grades)),
            cost="0.00008",
        )
        persist(row)
        return row

    monkeypatch.setattr(reviewer, "fetch", submit)
    for _ in range(2):
        result = reviewer.run(
            packet,
            rubric.read_text(),
            receipts,
            Decimal("0.025"),
            profile=reviewer.ECONOMY,
        )
        assert [x["critical"] for x in result["grades"][0]["grades"]] == [[], [2], []]
    assert len(calls) == 3
    proof = qualification.bind_review(
        packet, rubric, receipts, profile=reviewer.ECONOMY
    )
    assert proof["cost_usd"] == "0.00024"
    path = receipts / (reviewer.digest(calls[1]) + ".json")
    row = compare.read(path)
    row["content"] = row["content"].replace("beta 1", "alpha 1")
    write(path, row)
    with pytest.raises(ValueError, match="critical_evidence"):
        qualification.bind_review(packet, rubric, receipts, profile=reviewer.ECONOMY)


@pytest.mark.parametrize(
    "turn,verdict,quote",
    [
        (2, "fail", ""),
        (1, "wrong_time", ""),
        (1, "style", "x"),
        (1, "unresolved", ""),
        (1, "pass", "x"),
    ],
)
def test_unbound_critical_is_rejected(turn, verdict, quote):
    case = dict(id="a", answers=[[dict(text="x", truncated=False)]], _isolated=True)
    with pytest.raises(ValueError):
        reviewer.grades(
            case,
            json.dumps(
                dict(turns=[dict(turn=turn, verdict=verdict, quote=quote, reason="r")])
            ),
        )


def test_same_lease_reforecast(pack, tmp_path):
    from venom_module_academy.services.training_experiments import (
        gemma_vast_executor as executor,
    )
    from zipfile import ZipFile

    policy = dict(
        performance_mode="same_lease_v1",
        execution_estimates=assumptions(fast=True, qualified=False, mbps=500),
        probe_sha256="a" * 64,
        seconds=3240,
        max_cost_microusd=1000000,
        review_seconds=180,
        review_microusd=25000,
        collection_reserve_seconds=180,
    )
    option = planner.campaign_option(pack, policy)
    assert not option["qualified"]
    basis = option["performance_basis"]
    assert basis["reserve"] == 580

    def generation(folder, seconds):
        data = {"generation_seconds": seconds}
        proof = compare.fingerprint(data)
        write(
            folder / "generation-reply.json",
            dict(complete=True, request_sha256="req", sha256=proof, data=data),
        )
        write(folder / "generation-intent.json", dict(request_sha256="req"))
        return proof

    probe = tmp_path / "measurement"
    proof = generation(probe, 96)
    write(
        probe / "result.json",
        dict(
            manifest_sha256="a" * 64,
            gap_confirmed=True,
            generation_sha256=proof,
            request_sha256="req",
        ),
    )

    def latest(stage):
        return executor.measured_start(tmp_path, stage, basis, 3240)

    assert latest("control.train") == 3240 - 2500
    control = tmp_path / "vast/control"
    control.mkdir(parents=True)
    with ZipFile(control / "train.zip", "w") as archive:
        archive.writestr(
            "payload/metrics.json",
            json.dumps(dict(training_segments_seconds=[300, 180])),
        )
    write(
        control / "train-verified.json",
        dict(
            archive=executor.file_fingerprint(control / "train.zip"),
            result=dict(complete=True),
        ),
    )
    assert latest("control.dev") == 3240 - (580 + 480 + 288 * 4)
    generation(control, 960)
    assert latest("candidate.train") == 3240 - (580 + 480 + 96 * 5)
    assert latest("candidate.dev") == 3240 - (580 + 96 * 5)
    supervisor = executor.Supervisor(
        tmp_path,
        2900,
        lambda: 1800,
        latest_start={"candidate.train": 1988},
        measured_start=latest,
    )
    with pytest.raises(ValueError, match="window_exhausted"):
        supervisor.run("candidate.train", lambda: pytest.fail("late training"))
    assert compare.read(tmp_path / "window-stop.json")["stage"] == "candidate.train"
    (control / "train.zip").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="window_exhausted"):
        latest("candidate.train")
    policy["execution_estimates"] = assumptions(qualified=False)
    with pytest.raises(ValueError, match="window_invalid"):
        planner.campaign_option(pack, policy)


def test_dev96_windows_require_feasible_qualified_lease(pack):
    policy = dict(
        execution_estimates=assumptions(fast=True, mbps=500),
        probe_sha256="a" * 64,
        seconds=3240,
        max_cost_microusd=1000000,
        review_seconds=180,
        review_microusd=25000,
        collection_reserve_seconds=180,
    )
    assert planner.campaign_windows(pack, policy) == {
        "nf4": 2284,
        "control.train": 2212,
        "control.dev": 1828,
        "candidate.train": 1252,
        "candidate.dev": 868,
    }
    for change in (
        dict(seconds=3239),
        dict(review_seconds=179),
        dict(probe_sha256="b" * 64),
        dict(execution_estimates=assumptions(fast=True, qualified=False, mbps=500)),
        dict(execution_estimates=assumptions()),
    ):
        with pytest.raises(ValueError, match="execution_window_invalid"):
            planner.campaign_windows(pack, {**policy, **change})


def test_full_campaign_time_and_cost_from_frozen_inputs(pack):
    expected = [
        (assumptions(), 5110, 5470, None, {"wall_time", "vast_time"}),
        (assumptions(mbps=500), 4535, 4895, None, {"wall_time", "vast_time"}),
        (assumptions(fast=True, mbps=500), 3119, 3479, "vast", set()),
    ]
    for estimates, lease, wall, selected, blockers in expected:
        plan = planner.plan_pilot(pack, estimates)
        assert plan["target"] == selected
        assert plan["execution_authorized"] is False
        assert plan["workload"]["probe_turns"] == 24
        assert plan["workload"]["dev_turns"] == 96
        assert plan["lease_count"] == plan["weight_downloads_per_lease"] == 1
        option = plan["options"]["vast"]
        assert option["runtime_seconds"] == lease
        assert option["wall_seconds"] == wall
        assert option["lease_reservation_seconds"] == 3240
        assert option["total_reservation_microusd"] < 1_050_000
        assert option["stages"]["review"]["microusd"] == 25000
        assert option["stages"]["independent_review"]["seconds"] == 180
        assert set(option["blockers"]) == blockers
    longer = assumptions(mbps=500)
    longer.update(max_wall_seconds=5400, max_vast_seconds=5040)
    option = planner.plan_pilot(pack, longer)["options"]["vast"]
    assert option["lease_reservation_seconds"] == 3775
    assert option["blockers"] == ["vast_time"]

    expensive = assumptions(fast=True, mbps=500)
    expensive["vast"]["hourly_microusd"] = 1_000_000
    option = planner.plan_pilot(pack, expensive)["options"]["vast"]
    assert set(option["blockers"]) == {
        "vast_hourly_budget",
        "vast_budget",
        "total_budget",
    }

    with pytest.raises(ValueError, match="execution_plan_bundle_changed"):
        (pack / "candidate" / "input.zip").write_bytes(b"changed")
        planner.plan_pilot(pack, assumptions())


@pytest.mark.skipif(
    not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"),
    reason="explicit local archive verification",
)
def test_frozen_local_archive_on_stubs(tmp_path, monkeypatch):
    pack = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"]).resolve()
    _, calibration_report = _calibrate(pack, tmp_path, monkeypatch)
    independent = reviewer.Reviewer(
        model="fixture/independent", provider="Fixture", route="fixture"
    )
    profiles = (("review", reviewer.PRIMARY), ("independent", independent))
    waves = {
        name: _review_budget(
            pack,
            tmp_path,
            monkeypatch,
            name=name,
            profile=profile,
            charge="0.00055",
            duration=5,
        )
        for name, profile in profiles
    }
    refusals = {
        "cost": _review_budget(
            pack,
            tmp_path / "over-cost",
            monkeypatch,
            name="review",
            profile=reviewer.PRIMARY,
            charge=None,
            duration=5,
            error="job_budget",
        ),
        "time": _review_budget(
            pack,
            tmp_path / "over-time",
            monkeypatch,
            name="review",
            profile=reviewer.PRIMARY,
            charge="0.00055",
            duration=7,
            error="campaign_gemma_review_interrupted",
        ),
    }
    raw = compare.read(pack / "execution-estimates.json")
    fast = compare.read(pack / "execution-estimates-fast-stub.json")
    fast500 = dict(raw["vast"], download_mbps=500)
    scenarios = {
        "archived_200_mbps": planner.plan_pilot(pack, raw),
        "archived_500_mbps": planner.plan_pilot(pack, {**raw, "vast": fast500}),
        "fast_fixture": planner.plan_pilot(pack, fast),
    }
    assert scenarios["archived_200_mbps"]["scenario_target"] is None
    assert scenarios["archived_500_mbps"]["scenario_target"] is None
    assert scenarios["fast_fixture"]["scenario_target"] == "vast"
    assert all(plan["target"] is None for plan in scenarios.values())
    if estimates_path := os.getenv("ACADEMY_DEV96_VAST_ESTIMATES"):
        estimates = compare.read(Path(estimates_path))
        assert not estimates["vast"]["qualified"]
        plan = planner.plan_pilot(pack, estimates)
        assert not plan["execution_authorized"]
        stages = plan["options"]["vast"]["stages"]
        for wave, stage in (
            ("review", "review"),
            ("independent", "independent_review"),
        ):
            assert waves[wave]["calls"] == 32
            assert waves[wave]["seconds"] <= stages[stage]["seconds"]
            assert waves[wave]["fixture_microusd"] <= stages[stage]["microusd"]
        scenarios["selected_profile"] = plan
        for key, times in (
            (
                "one_more_second_per_turn",
                {"seconds_per_turn": estimates["vast"]["seconds_per_turn"] + 1},
            ),
            (
                "archived_compute",
                {
                    "seconds_per_turn": raw["vast"]["seconds_per_turn"],
                    "seconds_per_update": raw["vast"]["seconds_per_update"],
                },
            ),
        ):
            scenarios[key] = planner.plan_pilot(
                pack, {**estimates, "vast": {**estimates["vast"], **times}}
            )
    if os.getenv("ACADEMY_DEV96_FIXTURE_REPORT"):
        compare.atomic_json(
            Path(os.environ["ACADEMY_DEV96_FIXTURE_REPORT"]),
            {
                "status": "offline_only",
                "provider_cost_usd": 0,
                "operational_reviewer_checked": False,
                "calibration_fixture_result": calibration_report,
                "review_waves_fixture": waves,
                "review_refusals_fixture": refusals,
                "scenarios": scenarios,
            },
        )
