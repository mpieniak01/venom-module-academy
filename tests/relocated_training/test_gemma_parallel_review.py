"""Offline DEV96 concurrency, accounting and crash recovery."""

import json
import os
from decimal import Decimal
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace
import httpx
import pytest
from venom_module_academy.training.scripts.academy import gemma_remote_review as r
from venom_module_academy.services.training_experiments import (
    gemma_pair_review as reviews,
    remote_gemma as controller,
)


@pytest.fixture
def stub(tmp_path, monkeypatch):
    state = SimpleNamespace(
        calls=[], cost="0.000187", barrier=None, timeout=False, profile=r.PRIMARY
    )
    lock = Lock()

    def handler(req):
        if req.method == "GET":
            return httpx.Response(
                200, json={"data": {"usage_daily": 0, "limit_remaining": 2}}
            )
        payload = json.loads(req.content)
        with lock:
            state.calls.append(r.digest(payload))
            index = len(state.calls)
        if state.barrier and index <= 4:
            state.barrier.wait(timeout=5)
        if state.timeout and index == 1:
            raise httpx.ReadTimeout("unknown")
        grades = [
            dict(turn=i, verdict="pass", quote="", reason="")
            for i in json.loads(payload["messages"][-1]["content"]).get(
                "review_turns", range(1, 4)
            )
        ]
        return httpx.Response(
            200,
            json=dict(
                id=str(index),
                model=state.profile.model,
                provider=state.profile.provider,
                usage=dict(cost=state.cost),
                choices=[
                    dict(
                        finish_reason="stop",
                        message=dict(content=json.dumps(dict(turns=grades))),
                    )
                ],
            ),
        )

    monkeypatch.setattr(
        r,
        "_client",
        lambda stack, key: stack.enter_context(
            httpx.Client(transport=httpx.MockTransport(handler))
        ),
    )
    monkeypatch.setattr(r, "_credential", lambda: "stub")
    monkeypatch.setattr(r, "_ledger_root", lambda: tmp_path / "ledger")
    monkeypatch.setattr(
        r.runtime,
        "SETTINGS",
        SimpleNamespace(
            OPENROUTER_CONVERSATION_LIMIT_USD=0.025,
            OPENROUTER_MESSAGE_LIMIT_USD=0.01,
            OPENROUTER_DAILY_LIMIT_USD=1,
        ),
    )
    return state


def packet(count):
    return dict(
        bundle_id="a" * 64,
        cases=[
            dict(
                id=str(i),
                turns=["a", "b", "c"],
                answers=[[dict(text=str(i), truncated=False)] * 3],
            )
            for i in range(count)
        ],
    )


def run(root, data, **kwargs):
    return r.run(
        data,
        r.ISOLATED,
        root / "review",
        kwargs.pop("budget", "0.025"),
        workers=4,
        cache_root=root / "cache",
        **kwargs,
    )


def test_unknown_post_blocks_resend(tmp_path, stub):
    stub.barrier = Barrier(4)
    stub.timeout = True
    with pytest.raises(httpx.ReadTimeout):
        run(tmp_path, packet(7))
    count = len(stub.calls)
    with pytest.raises(ValueError, match="reconcile_receipt"):
        run(tmp_path, packet(7))
    assert len(stub.calls) == count
    assert 4 <= count <= 7
    assert len(set(stub.calls)) == len(stub.calls)


def test_resume_controller_after_process_loss(tmp_path, stub, monkeypatch):
    data = packet(7)
    data["cases"].append(dict(data["cases"][0], id="duplicate"))
    blind = tmp_path / "blind"
    blind.mkdir()
    (blind / "reviewer.json").write_text(json.dumps(data))
    (tmp_path / "rubric.md").write_text(r.ISOLATED)
    plan = dict(
        competence={"target": reviews.dev96.TARGET},
        rubric_sha256=reviews.sha256(r.ISOLATED.encode()).hexdigest(),
    )
    state = dict(plan=plan, receipts={}, cost_microusd=0, stop_requested=False)
    intent = dict(
        reviews.prepare(tmp_path, state, "review"),
        name="review",
        operation_id="d" * 64,
        max_cost_microusd=25000,
        deadline_at=180,
    )
    state["intents"] = {"review": intent}
    monkeypatch.setattr(controller, "inputs", lambda directory: directory)
    monkeypatch.setattr(controller, "check", lambda *args: None)

    def resume():
        controller._operation(
            tmp_path,
            state,
            SimpleNamespace(review_cache=tmp_path / "cache"),
            "review",
            lambda: 0,
        )

    original = r.atomic_json

    def crash(path, value):
        original(path, value)
        if path.name == "progress.json":
            raise RuntimeError("interrupted")

    monkeypatch.setattr(r, "atomic_json", crash)
    with pytest.raises(RuntimeError, match="interrupted"):
        resume()
    assert len(stub.calls) == 4
    monkeypatch.setattr(r, "atomic_json", original)
    resume()
    assert state["next_step"] == "independent"
    assert state["cost_microusd"] == 7 * 187
    assert len(stub.calls) == len(set(stub.calls)) == 7
    assert len(json.loads((tmp_path / "review/review.json").read_text())["grades"]) == 8


def test_cap_includes_siblings(tmp_path, stub):
    data = packet(6)
    job = r.request(r.review_cases(data["cases"], r.ISOLATED)[0], r.ISOLATED)
    cap = r.reserve(job)
    stub.cost = str(cap)
    for _ in range(2):
        with pytest.raises(ValueError, match="job_budget"):
            run(tmp_path, data, budget=2 * cap)
        assert len(stub.calls) == 2


@pytest.mark.skipif(
    not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"), reason="requires frozen local panel"
)
def test_frozen_parallel_budget(tmp_path, stub, monkeypatch):
    pack = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])

    def read(name):
        return json.loads((pack / name).read_text())

    policy = read("campaign.json")["vast"]
    baseline = read("launch-readiness.json")["simulation_only"]
    rubric = (pack / "rubric.md").read_text()
    data = dict(
        bundle_id="a" * 64,
        cases=[
            dict(
                c,
                answers=[
                    [dict(text=f"{i} {t}", truncated=False) for t in c["expected"]]
                    for i in range(3)
                ],
            )
            for c in read("dev.json")
        ],
    )
    actual = r.atomic_json
    waves = []

    def record(path, value):
        if path.name == "progress.json" and "remaining" in value:
            waves.append(value["requests"])
        actual(path, value)

    monkeypatch.setattr(r, "atomic_json", record)
    results = {}
    for name, price, seconds in [
        ("primary", 187, 6.17),
        ("secondary", 200, 6.5),
        ("expensive", 273, 5.19),
    ]:
        stub.profile = (
            r.PRIMARY
            if name != "secondary"
            else r.Reviewer(model="stub/second", provider="Stub", route="stub")
        )
        stub.cost = str(Decimal(price) / 1000000)
        waves.clear()
        stub.calls.clear()
        root = tmp_path / name

        def execute():
            return r.run(
                data,
                rubric,
                root / "review",
                Decimal(policy["review_microusd"]) / 1000000,
                workers=4,
                profile=stub.profile,
                cache_root=root / "cache",
            )

        if name == "expensive":
            with pytest.raises(ValueError, match="job_budget"):
                execute()
            assert 0 < len(stub.calls) < 96
        else:
            assert execute() == execute()
            assert len(stub.calls) == len(set(stub.calls)) == 96
        # Virtual lanes, independent of host CPU and filesystem scheduling.
        lanes = [0.0] * 4
        durations = (
            [
                1.96,
                6.6,
                6.3,
                4.5,
                5.3,
                10.8,
                9.0,
                5.6,
                4.8,
                5.7,
                3.5,
                4.9,
                4.5,
                4.8,
                6.1,
                5.6,
                5.0,
                6.7,
                5.8,
                7.4,
                4.6,
                10.1,
                5.9,
                12.4,
            ]
            if name == "primary"
            else [seconds]
        )
        for i in range(len(stub.calls)):
            lanes[lanes.index(min(lanes))] += durations[i % len(durations)]
        assert waves[-1] == len(stub.calls)
        results[name] = dict(
            calls=len(stub.calls),
            seconds=round(max(lanes), 2),
            microusd=len(stub.calls) * price,
        )
    complete = [results[k] for k in ("primary", "secondary")]
    assert all(x["seconds"] <= policy["review_seconds"] for x in complete)
    total = (
        baseline["total_microusd"]
        - 2 * policy["review_microusd"]
        + sum(x["microusd"] for x in complete)
    )
    wall = baseline["runtime_seconds"] + sum(x["seconds"] for x in complete)
    print(json.dumps(dict(waves=results, total_microusd=total, seconds=wall)))
    assert total <= 1050000 and wall <= 3600


def test_parallel_daily_budget_and_stop(tmp_path, stub, monkeypatch):
    data = packet(5)
    job = r.request(r.review_cases(data["cases"], r.ISOLATED)[0], r.ISOLATED)
    monkeypatch.setattr(
        r.runtime.SETTINGS, "OPENROUTER_DAILY_LIMIT_USD", 3 * r.reserve(job)
    )
    with pytest.raises(ValueError, match="openrouter_budget"):
        run(tmp_path, data)
    assert not stub.calls
    monkeypatch.setattr(r.runtime.SETTINGS, "OPENROUTER_DAILY_LIMIT_USD", 1)

    def stop():
        if len(stub.calls) >= 4:
            raise ValueError("stop")

    with pytest.raises(ValueError, match="stop"):
        run(tmp_path, data, before_request=stop)
    assert len(stub.calls) == 4


def test_out_of_order_settlement_counts_before_new_work(tmp_path, stub, monkeypatch):
    data = packet(4)
    job = r.request(r.review_cases(data["cases"], r.ISOLATED)[0], r.ISOLATED)
    cap = r.reserve(job)
    # Simulate a process dying before its first POST. Other jobs have settled.
    barrier = Barrier(4)
    first = r.digest(job)

    def interrupted(client, payload, *args, **kwargs):
        barrier.wait(timeout=5)
        if r.digest(payload) == first:
            raise RuntimeError("interrupted")
        return submit(client, payload, *args, **kwargs)

    submit = r.fetch
    monkeypatch.setattr(r, "fetch", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        run(tmp_path, data, budget=4 * cap)
    assert len(stub.calls) == 3
    monkeypatch.setattr(r, "fetch", submit)
    run(tmp_path, data, budget=4 * cap)
    assert len(set(stub.calls)) == len(stub.calls) == 4
    assert Decimal(
        json.loads((tmp_path / "review/progress.json").read_text())["usd"]
    ) == 4 * Decimal(stub.cost)


def test_free_slot_starts_next_job_before_slowest_returns(tmp_path, stub, monkeypatch):
    from threading import Event

    slow = Event()
    fifth = Event()
    original = r.fetch

    def delayed(client, payload, *args, **kwargs):
        index = int(
            json.loads(payload["messages"][1]["content"])["answers"][0][0]["text"]
        )
        if index == 0:
            slow.set()
            assert fifth.wait(timeout=10)
        elif index == 4:
            assert slow.wait(timeout=10)
            fifth.set()
        return original(client, payload, *args, **kwargs)

    monkeypatch.setattr(r, "fetch", delayed)
    result = run(tmp_path, packet(5))
    assert [row["id"] for row in result["grades"]] == list("01234")
    assert len(stub.calls) == 5


def test_two_votes_cannot_override_contradiction():
    rules = [[dict(skill="retention", accept=["nowe"], reject=["stare"])]]
    for text, reason in [("stare", "contradiction"), ("inne", "unconfirmed")]:
        flags = reviews.disputed_turns(
            [dict(text=text)], rules, {"pass": "1", "critical": []}
        )
        assert flags == {1: reason}
        result = reviews.reconcile_evidence(
            {"status": "confirmation_required"}, {"flags": [{"reason": reason}]}
        )
        if reason == "contradiction":
            assert (
                result["status"] == "unresolved"
                and result["next_step"] == "keep_parent"
            )
        else:
            assert result["status"] == "confirmation_required"


def test_archive_mini_price_and_privacy():
    case = r.review_cases(packet(1)["cases"], r.ISOLATED)[0]
    job = r.request(case, r.ISOLATED, profile=r.ARCHIVE_MINI)
    assert job["provider"]["zdr"] and job["provider"]["data_collection"] == "deny"
    assert job["provider"]["max_price"] == dict(prompt=0.75, completion=4.5, request=0)
    assert r.reserve(job) > r.reserve(r.request(case, r.ISOLATED))


def test_selective_source_and_indices():
    rule = dict(skill="correction", accept=["X17", "x17"])
    assert reviews.source_conflict("X170", [rule], ["Podaj X17"])
    assert not reviews.source_conflict("x17", [rule], ["Podaj X17"])
    assert not reviews.source_conflict("opis", [rule], ["Podaj opis"])
    assert reviews.source_conflict("X17\nuwaga", [rule], ["Podaj jeden wiersz z X17"])
    assert not reviews.source_conflict("opis", [dict(accept=["opis", "X17"])], ["X17"])
    case = dict(packet(1)["cases"][0], review_turns=[2, 3], _isolated=True)
    raw = json.dumps(
        dict(
            turns=[
                dict(turn=2, verdict="wrong_place", quote="0", reason="miejsce"),
                dict(turn=3, verdict="pass", quote="", reason=""),
            ]
        )
    )
    grade = r.grades(case, raw)["grades"][0]
    assert grade["critical"] == [1]
    with pytest.raises(ValueError, match="unresolved_review"):
        r.grades(case, raw.replace('"turn": 2', '"turn": 1'))
    second = dict(
        bundle_id="x",
        reviewer_id="b",
        arms={"a": {"c": grade}},
        review_turns={"c": [2, 3]},
    )
    campaign = dict(bundle_id="x", reviewer_sha256="a", independent_review=second)
    marks = {"a": {"c": ("101", (2,), False)}}
    assert not reviews.decision._secondary(campaign, marks, exact_turns=True)[
        "disagreements"
    ]
    for bad in ([1, 3], [2, 2], [True, 2], [], [2, 4]):
        second["review_turns"]["c"] = bad
        with pytest.raises(ValueError, match="selection_invalid"):
            reviews.decision._secondary(campaign, marks, exact_turns=True)


@pytest.mark.skipif(
    not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"), reason="requires frozen local panel"
)
def test_selective_dev96(tmp_path, stub, monkeypatch):
    pack = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    cases = json.loads((pack / "dev.json").read_text())
    labels = ["base", "control", "candidate"]
    data = dict(
        bundle_id="a" * 64,
        cases=[
            dict(
                c,
                answers=[
                    [
                        dict(text=text + " " * i, truncated=False)
                        for text in c["expected"]
                    ]
                    for i in range(3)
                ],
            )
            for c in cases
        ],
    )
    mapping = {c["id"]: labels for c in cases}
    comparison = dict(
        case_families={c["id"]: c["family_id"] for c in cases},
        arms={
            label: dict(cases={cid: {"pass": "111", "critical": []} for cid in mapping})
            for label in labels
        },
    )
    audit = [min(comparison["case_families"].values(), key=r.digest)]

    def select():
        return reviews.route(data, comparison, audit, mapping, selective=True)

    clean, log = select()
    assert not log.get("evidence_holds")
    assert not log["flags"] and len(clean["cases"]) == 1
    assert len(cases) == 32
    # Exercise every position on a different single-defect packet.
    count = 0
    for case in data["cases"]:
        for variant in case["answers"]:
            for turn, answer in enumerate(variant, 1):
                original = answer["text"]
                answer["text"] = "Treść zastępcza."
                _, routed = select()
                assert len(routed["flags"]) == 1
                assert routed["flags"][0]["turn"] == turn
                assert turn in routed["review_turns"][case["id"]]
                count += 1
                answer["text"] = original
    assert count == 288
    target = data["cases"][0]
    assert target["family_id"] not in audit
    answer = target["answers"][0][1]
    answer["text"] = answer["text"].replace("F42", "")
    subset, log = select()
    assert len(log["flags"]) == 1 and log["flags"][0]["reason"] == "source_missing"
    assert (
        reviews.reconcile_evidence(dict(status="confirmation_required"), log)["status"]
        == "unresolved"
    )
    case = next(c for c in subset["cases"] if c["id"] == target["id"])
    assert case["review_turns"] == [2] and len(case["turns"]) == 2
    assert "expected" not in case
    rubric = (pack / "rubric.md").read_text()

    def execute(name, packet):
        return r.run(
            packet,
            rubric,
            tmp_path / name,
            "0.025",
            workers=4,
            profile=stub.profile,
            cache_root=tmp_path / "cache",
        )

    stub.cost = "0.000230"
    execute("review", data)
    assert len(stub.calls) == 96
    stub.calls.clear()
    stub.profile = r.ARCHIVE_MINI
    stub.cost = "0.001860"
    assert execute("independent", subset) == execute("independent", subset)
    assert len(stub.calls) == 6
    proof = reviews.qualification.bind_review(
        subset, pack / "rubric.md", tmp_path / "independent", profile=stub.profile
    )
    assert Decimal(proof["cost_usd"]) == Decimal("0.01116")
    blind = tmp_path / "blind"
    blind.mkdir()
    r.atomic_json(blind / "key.json", dict(salt="b" * 64, mapping=mapping))
    r.atomic_json(blind / "reviewer.json", data)
    source = json.loads((pack / "campaign.json").read_text())
    plan = reviews.policy(
        dict(source, selective_review=True, audit_families=audit), cases, r.ISOLATED
    )
    plan.update(
        competence=dict(target=reviews.dev96.TARGET),
        rubric_sha256=proof["rubric_sha256"],
        reviewer_sha256=reviews.qualification.reviewer_sha256(),
    )
    state = dict(plan=plan, intents={}, receipts={})
    for name, pkt, profile, price in [
        ("review", data, r.PRIMARY, 22080),
        ("independent", subset, stub.profile, 11160),
    ]:
        state["intents"][name] = reviews.prepare(tmp_path, state, name, comparison)
        assert state["intents"][name]["packet_sha256"] == reviews.compare.fingerprint(
            pkt
        )
        saved = json.loads((tmp_path / name / "review.json").read_text())
        state["receipts"][name] = dict(
            review_sha256=reviews.compare.fingerprint(saved), cost_microusd=price
        )

    def positive(comp, candidate, registered, **kw):
        campaign = registered["campaign_review"]
        marks = reviews.qualification._unblind(
            campaign["unblinding"]["review"], campaign["unblinding"]["key"]
        )
        assert not reviews.decision._secondary(campaign, marks, exact_turns=True)[
            "disagreements"
        ]
        return dict(
            status="confirmation_required",
            next_step="confirmation",
            reasons=[],
            activation_authorized=False,
        )

    monkeypatch.setattr(reviews.decision, "decide", positive)
    result = reviews.evaluate(tmp_path, state, comparison, pack / "rubric.md", {})
    assert result["status"] == "unresolved" and Decimal(
        result["review_cost_usd"]
    ) == Decimal("0.03324")
    assert result["blocker_impact"]["affected_turns"] > 0
    assert (
        result["blocker_impact"]["without_evidence_gates"]["status"]
        == "confirmation_required"
    )
    r.atomic_json(blind / "routing.json", {})
    with pytest.raises(ValueError, match="sample_changed"):
        reviews.evaluate(tmp_path, state, comparison, pack / "rubric.md", {})
    base = json.loads((pack / "launch-readiness.json").read_text())["simulation_only"]
    reserved = sum(
        base["stages"][key]["microusd"] for key in ("review", "independent_review")
    )
    total = base["total_microusd"] - reserved + 96 * 230 + len(stub.calls) * 1860
    assert total <= 1050000 and base["runtime_seconds"] + 360 <= 3600
    for c in data["cases"][1:6]:
        c["answers"][1][2]["text"] = "Treść zastępcza."
    overload, log = select()
    assert len(log["flags"]) == 6
    stub.calls.clear()
    with pytest.raises(ValueError, match="job_budget"):
        execute("overload", overload)
    assert not stub.calls
    forecast = json.loads((tmp_path / "overload/budget-forecast.json").read_text())
    assert forecast["pending_jobs"] == 15 and not forecast["fits"]
    assert Decimal(forecast["forecast_usd"]) == Decimal("0.02790")
    cached = json.loads((tmp_path / "independent/budget-forecast.json").read_text())
    assert cached["pending_jobs"] == 0 and Decimal(cached["spent_usd"]) == Decimal(
        "0.01116"
    )
    print(
        json.dumps(
            dict(
                audit=audit,
                positions=count,
                total_microusd=total,
                overload_calls=len(stub.calls),
                overload_jobs=len(overload["cases"]) * 3,
            )
        )
    )


def test_mini_forecast_reservations():
    d = Decimal
    result = r.mini_forecast([d(".005"), d(".012")], d(".002"), d(".014"))
    assert result["fits"] and d(result["required_with_reservation_usd"]) == d(".014")
    blocked = r.mini_forecast([d(".010")] * 2, d(".002"), d(".013"))
    assert not blocked["fits"] and d(blocked["forecast_usd"]) < d(".013")


def test_review_pool_limits_and_release(stub):
    source = dict(review_reserves_microusd=dict(review=30000, independent=220000))
    plan = dict(
        lease_scope="campaign_v1",
        request=dict(max_cost_microusd=1050000),
        competence=dict(target=reviews.dev96.TARGET, max_microusd=1050000),
        vast=dict(max_cost_microusd=1000000, review_microusd=25000),
    )
    state = dict(
        plan=plan,
        cleanup=dict(state="pending"),
        receipts=dict(control=dict(cost_microusd=800000)),
        cost_microusd=800000,
    )
    assert reviews.review_limit(state, "review", 250000) == 25000
    for bad in (
        None,
        {},
        dict(review=True, independent=220000),
        dict(review=30000, independent=1020000),
    ):
        with pytest.raises(ValueError, match="reserves_invalid"):
            reviews.allocate_budget(plan, dict(review_reserves_microusd=bad))
    reviews.allocate_budget(plan, source)
    assert plan["vast"]["max_cost_microusd"] == 800000
    with pytest.raises(ValueError, match="provider_limit"):
        reviews.check_provider_limits(plan)
    with pytest.raises(ValueError, match="lease_unconfirmed"):
        reviews.review_limit(state, "review", 250000)
    state["cleanup"]["state"] = "released"
    state["receipts"]["control"]["released"] = True
    assert reviews.review_limit(state, "review", 250000) == 30000
    state["receipts"]["review"] = dict(cost_microusd=26177)
    state["cost_microusd"] = 826177
    assert reviews.review_limit(state, "independent", 223823) == 223823
    state["cost_microusd"] = 830001
    with pytest.raises(ValueError, match="pool_exhausted"):
        reviews.review_limit(state, "independent", 219999)


@pytest.mark.skipif(
    not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"), reason="requires frozen local panel"
)
def test_pooled_dev96(tmp_path, stub, monkeypatch):
    pack = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    directory = tmp_path / pack.name
    directory.mkdir()
    read = controller.read_object
    source = read(pack / "campaign.json")
    spec = controller.GemmaSpec.model_validate(read(pack / "request.json"))
    # Exercise the full 96-job budget even when the fixture samples fewer families.
    source.update(
        audit_families=[
            case["family_id"] for case in json.loads((pack / "dev.json").read_text())
        ],
        automatic_start=True,
        independent_review_ready=True,
        selective_review=True,
        review_reserves_microusd=dict(review=30000, independent=220000),
    )

    def local(path):
        if path == pack / "campaign.json":
            return source
        if path == pack / "qualification.json":
            return {"offline": True}
        return read(path)

    monkeypatch.setattr(controller, "inputs", lambda _: pack)
    monkeypatch.setattr(controller, "read_object", local)
    monkeypatch.setattr(
        controller.qualification, "verify", lambda *a, **kw: dict(qualified=True)
    )
    monkeypatch.setattr(r.runtime.SETTINGS, "OPENROUTER_CONVERSATION_LIMIT_USD", 0.25)
    original_vast = json.dumps(source["vast"], sort_keys=True)
    plan = controller.plan(directory, spec)
    assert not plan["blockers"] and plan["vast"]["max_cost_microusd"] == 800000
    assert plan["review_pool"]["required_total_microusd"] == 915067
    assert json.dumps(source["vast"], sort_keys=True) == original_vast
    reviews.check_provider_limits(plan)
    assert plan["vast"]["seconds"] + 2 * plan["vast"]["review_seconds"] <= 3600
    source["review_reserves_microusd"]["independent"] = 400000
    with pytest.raises(ValueError, match="inputs_invalid"):
        controller.plan(directory, spec)
    state = dict(
        plan=plan,
        cleanup=dict(state="released"),
        receipts=dict(control=dict(released=True, cost_microusd=800000)),
        cost_microusd=800000,
    )
    cases = json.loads((pack / "dev.json").read_text())
    data = dict(
        bundle_id="a" * 64,
        cases=[
            dict(
                c,
                answers=[
                    [
                        dict(text=text + " " * i, truncated=False)
                        for text in c["expected"]
                    ]
                    for i in range(3)
                ],
            )
            for c in cases
        ],
    )
    blind = directory / "blind"
    blind.mkdir()
    r.atomic_json(blind / "reviewer.json", data)
    labels = ["base", "control", "candidate"]
    mapping = {c["id"]: labels for c in cases}
    r.atomic_json(blind / "key.json", dict(salt="b" * 64, mapping=mapping))
    comparison = dict(
        case_families={c["id"]: c["family_id"] for c in cases},
        arms={
            label: dict(cases={cid: {"pass": "111", "critical": []} for cid in mapping})
            for label in labels
        },
    )
    for name, price, profile in [
        ("review", "0.000273", r.PRIMARY),
        ("independent", "0.002084", r.ARCHIVE_MINI),
    ]:
        stub.profile = profile
        stub.cost = price
        stub.calls.clear()
        remaining = 1050000 - state["cost_microusd"]
        intent = dict(
            reviews.prepare(directory, state, name, comparison),
            name=name,
            operation_id="a" * 64,
            deadline_at=180,
            max_cost_microusd=reviews.review_limit(state, name, remaining),
        )

        def execute():
            return reviews.run(
                intent,
                directory,
                pack / "rubric.md",
                cache_root=tmp_path / "cache",
                clock=lambda: 0,
            )

        receipt = execute()
        assert receipt == execute() and len(stub.calls) == 96
        state["receipts"][name] = receipt
        state["cost_microusd"] += receipt["cost_microusd"]
    assert state["cost_microusd"] == 1026272


@pytest.mark.parametrize("billing,blocked", [("pending", True), ("provisional", False)])
def test_shared_impact_preserves_other_gates(tmp_path, billing, blocked):
    item = dict(case_id="id", turn=3, variant=1, reason="unsupported_rejection")
    routing = dict(flags=[], evidence_holds=[item])
    result = dict(
        status="confirmation_required",
        next_step="confirmation",
        reasons=[],
        activation_authorized=False,
        competence=dict(extra_passes=1, reasons=[]),
    )
    primary = dict(
        arms={"control": dict(cases={"id": {"pass": "110", "critical": []}})}
    )
    second = dict(
        arms={"control": {"id": {"pass": "0", "critical": []}}},
        review_turns={"id": [3]},
    )
    mapping = {"id": ["control"]}
    reviews.record_impact(result, routing, mapping, primary, second)
    args = (dict(max_microusd=10), 5, 1, billing)
    state = dict(
        result=result,
        stop_requested=False,
        receipts={},
        campaign_id="stub",
        plan_sha256="b" * 64,
        plan=dict(competence=args[0]),
        intents={},
        cost_microusd=5,
        billing=billing,
        cleanup={},
        evidence={},
        started_at=0,
        error=None,
    )
    controller._report(tmp_path, state, 1)
    impact = json.loads((tmp_path / "report.json").read_text())["result"][
        "blocker_impact"
    ]
    assert impact["actual"]["status"] == "unresolved"
    assert impact["by_review_pair"] == {"shared_rejection": 1}
    assert impact["without_shared_rejection_holds"]["next_step_changed"] is not blocked
    assert result["status"] == "unresolved" and not result["activation_authorized"]
    assert "cost_unknown" not in impact["without_evidence_gates"]["reasons"] or blocked
    if blocked:
        assert impact["without_evidence_gates"]["reasons"] == ["cost_unknown"]


@pytest.mark.parametrize(
    "grade,expected",
    [
        (None, "missing"),
        ({"pass": "0", "critical": [], "unresolved": True}, "uncertain"),
        ({"pass": "1", "critical": []}, "disagreement"),
        ({"pass": "0", "critical": [1]}, "disagreement"),
        ({"pass": "0", "critical": []}, "shared_rejection"),
    ],
)
def test_impact_multiple_holds(grade, expected):
    a = dict(case_id="c", turn=1, variant=1, reason="unsupported_rejection")
    b = dict(case_id="c", turn=2, variant=1, reason="source_missing")
    routing = dict(flags=[b], evidence_holds=[a, b])
    result = dict(status="confirmation_required", next_step="confirmation", reasons=[])
    reviews.record_impact(
        result,
        routing,
        {"c": ["base"]},
        dict(arms={"base": dict(cases={"c": {"pass": "01", "critical": []}})}),
        dict(arms={"base": {"c": grade}}, review_turns={"c": [1]}),
    )
    impact = result["blocker_impact"]
    assert impact["affected_turns"] == 2
    assert impact["by_review_pair"][expected] == (2 if expected == "missing" else 1)
    assert impact["without_shared_rejection_holds"]["status"] == "unresolved"
    assert impact["without_evidence_gates"]["status"] == "confirmation_required"


def test_key_headroom(stub, tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    r.check_review_credit(250000, cache)
    monkeypatch.setattr(
        r, "_pending_reservations", lambda *args: {"old": Decimal("0.001")}
    )
    r.runtime.SETTINGS.OPENROUTER_DAILY_LIMIT_USD = 0.25
    with pytest.raises(ValueError, match="daily_headroom"):
        r.check_review_credit(250000, cache)
    r.runtime.SETTINGS.OPENROUTER_DAILY_LIMIT_USD = 2
    with pytest.raises(ValueError, match="credit_floor"):
        r.check_review_credit(1300000, cache)
    r.check_review_credit(1299000, cache)
    assert not stub.calls


def test_dispute_report_blind_positions():
    labels = ["candidate", "base", "control"]
    case = dict(
        id="x",
        turns=["Termin o 14:15.", "Zmień godzinę na 15:10.", "Koniec."],
        criteria=[[dict(skill="correction", input_ok=True, accept=["15:10"])]] * 3,
        answers=[[dict(text="O 14.15.", truncated=False)] * 3 for _ in labels],
    )
    first = dict(
        arms={
            label: dict(cases={"x": {"pass": "101", "critical": [2]}})
            for label in labels
        }
    )
    second = dict(
        arms={label: {"x": {"pass": "1", "critical": []}} for label in labels}
    )
    routing = dict(review_turns={"x": [2]}, flags=[])

    def replay():
        return reviews.dispute_report(
            dict(cases=[case]), routing, {"x": labels}, first, second
        )

    report = replay()
    assert report["disputed"] == report["supported"] == 3
    assert report["pending"] == report["overrides"] == 0
    assert [x["variant"] for x in report["findings"]] == [1, 2, 3]
    assert report == replay()
    case["answers"][0][1]["truncated"] = True
    assert replay()["pending"] == 1
    routing["flags"] = [dict(case_id="x", turn=2, variant=2, reason="source_missing")]
    assert replay()["pending"] == 2
    second["arms"]["control"]["x"] = {"pass": "0", "critical": [1]}
    assert replay()["disputed"] == 2
    assert first["arms"]["base"]["cases"]["x"]["critical"] == [2]


def test_validation_and_stop_before_post(tmp_path, stub):
    data = packet(1)
    with pytest.raises(ValueError, match="invalid_review_workers"):
        r.run(data, r.ISOLATED, tmp_path / "review", "0.025", workers=0)
    assert not (tmp_path / "review/manifest.json").exists()

    def stop():
        if list((tmp_path / "review").glob("*.ledger")):
            raise ValueError("stop")

    with pytest.raises(ValueError, match="stop"):
        run(tmp_path, data, before_request=stop)
    assert not stub.calls
    run(tmp_path, data)
    assert len(stub.calls) == 1
    intent = dict(name="review", operation_id="d" * 64)
    assert reviews.reconcile_interrupted(intent, tmp_path)["cost_microusd"] == 187
    assert len(stub.calls) == 1


def test_budget_refresh_only_before_dispatch(tmp_path, stub, monkeypatch):
    original = r.fetch
    blocked = []

    def delayed(client, payload, *args, **kwargs):
        if not blocked:
            blocked.append(r.digest(payload))
            raise ValueError("openrouter_budget")
        return original(client, payload, *args, **kwargs)

    monkeypatch.setattr(r, "fetch", delayed)
    run(tmp_path, packet(2))
    assert len(set(stub.calls)) == len(stub.calls) == 2
    assert blocked[0] == stub.calls[-1]


@pytest.mark.parametrize("workers", [1, 2])
def test_pre_reservation_crash_can_resume(tmp_path, stub, monkeypatch, workers):
    original = r.ReviewCache.write
    data = packet(1)

    def crash(*args):
        raise RuntimeError("before ledger write")

    def resume():
        r.run(
            data,
            r.ISOLATED,
            tmp_path / "review",
            "0.025",
            workers=workers,
            cache_root=tmp_path / "cache",
        )

    monkeypatch.setattr(r.ReviewCache, "write", crash)
    with pytest.raises(RuntimeError, match="before ledger write"):
        resume()
    assert not stub.calls
    monkeypatch.setattr(r.ReviewCache, "write", original)
    resume()
    assert len(stub.calls) == 1
