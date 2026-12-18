"""Offline acceptance through the real routes, supervisor, evidence and decision."""

from contextlib import nullcontext
from datetime import timedelta
import hashlib
import json
import random
import socket
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from venom_module_academy.api.routes import academy_experiment_campaigns as routes
from venom_module_academy.services.training_experiments import (
    gemma_pair_review,
    gemma_vast_executor as vast,
    remote_text,
    remote_text_supervisor,
)
from venom_module_academy.training.scripts.academy import (
    gemma_conversation_compare as compare,
    gemma_remote_review as reviewer,
    gemma_review_qualification as qualification,
)

from . import test_gemma4_operator_cli as fixtures

saved_gemma_campaign = fixtures.saved_gemma_campaign
sealed_conversations = fixtures.sealed_conversations

BASE = "/api/v1/academy/experiments/campaigns/remote/text"
SPEC = {
    "program": "gemma_pair_v1",
    "campaign_id": "pilot",
    "max_seconds": 60,
    "max_cost_microusd": 20000,
}
write = compare.atomic_json


class Provider:
    def __init__(self, source, identities):
        self.source = source
        self.identities = identities
        self.calls = []
        self.released = []
        self.receipts = {}
        self.disconnect = None
        self.unknown = False
        self.failures = {"candidate": {"B"}}
        self.dispute = False
        self.requests = []
        self.review_cache = source.parent / "cache"

    def submit(self, intent, directory):
        name = intent["name"]
        assert compare.read(directory / "state.json")["intents"][name] == intent
        self.calls.append(name)
        assert name in ("control", "candidate")
        receipt = {
            "operation_id": intent["operation_id"],
            "resource_id": "vm-" + name,
            "cost_microusd": 10,
        }
        self.receipts[name] = receipt
        if self.disconnect == name:
            raise ConnectionError("lost reply")
        return receipt

    def reconcile(self, intent, directory):
        if not self.unknown:
            return self.receipts[intent["name"]]

    def collect(self, intent, receipt, directory):
        arm = intent["name"]
        for name in ["base", "control"] if arm == "control" else ["candidate"]:
            folder = directory / name
            folder.mkdir(exist_ok=True)
            identity = self.identities[name]
            write(folder / "identity.json", identity)
            seal = compare.fingerprint(identity)
            rows = []
            for case in compare.read(self.source / "dev.json"):
                turns = [
                    {"user": q, "answer": q, "cutoff": False} for q in case["turns"]
                ]
                if case["id"] in self.failures.get(name, set()):
                    turns[-1]["answer"] = "?"
                row = {
                    "id": case["id"],
                    "identity": seal,
                    "turns": turns,
                    "sha256": compare.fingerprint(turns),
                }
                write(folder / (case["id"] + ".json"), row)
                rows.append(row)
            write(
                folder / "complete.json",
                {
                    "identity": seal,
                    "conversations": 2,
                    "turns": 4,
                    "sha256": compare.fingerprint(rows),
                    "diagnostic_only": True,
                },
            )

    def release(self, intent, receipt, directory):
        self.released.append(intent["name"])

    def respond(self, request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": {"usage_daily": 0}})
        payload = json.loads(request.content)
        model = payload["model"]
        self.requests.append(model)
        case = json.loads(payload["messages"][-1]["content"])
        assert "family_id" not in case and "id" not in case
        grades = []
        for answer in case["answers"]:
            bits = "".join(
                "1" if t["text"] == q and not t["truncated"] else "0"
                for t, q in zip(answer, case["turns"], strict=True)
            )
            if self.dispute and model != reviewer.MODEL:
                bits = "00"
            grades.append(
                {
                    "marks": bits,
                    "reason": "echo check",
                    "critical": [],
                    "unresolved": False,
                }
            )
        return httpx.Response(
            200,
            json={
                "id": reviewer.digest(payload),
                "model": model,
                "provider": reviewer.PROVIDER if model == reviewer.MODEL else "Test",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"grades": grades})},
                    }
                ],
                "usage": {"cost": "0.000001"},
            },
        )


@pytest.fixture
def setup(tmp_path, sealed_conversations, saved_gemma_campaign, monkeypatch):
    monkeypatch.setattr(
        socket.socket, "connect", lambda *_: pytest.fail("external connection")
    )
    monkeypatch.setattr(remote_text, "ensure_data_mutation_allowed", lambda _: None)
    # Equal blinding entropy only in this test, so both complete report digests must match.
    monkeypatch.setattr(compare, "SystemRandom", lambda: random.Random(42))
    monkeypatch.setattr(compare, "token_hex", lambda n: "ab" * n)
    _, _, cases, folders, _ = sealed_conversations
    _, calibration = saved_gemma_campaign

    execute = gemma_pair_review.run

    def create(name):
        root = tmp_path / name
        source = root / "gemma-remote/pilot"
        source.mkdir(parents=True)
        write(
            source / "dev.json",
            [
                {
                    **c,
                    "family_id": "dev-" + c["id"],
                    "turns": [c["id"] + q for q in c["turns"]],
                }
                for c in cases
            ],
        )
        panel = compare.read_panel(source / "dev.json")[1]
        (source / "rubric.md").write_text("Zatwierdzona rubryka")
        write(source / "qualification.json", qualification.register(calibration))
        identities = {}
        for arm in ("base", "control", "candidate"):
            identity = compare.read(
                folders["base" if arm == "base" else "adapter"] / "identity.json"
            )
            identity["profile"]["panel"] = panel
            if name == "vast":
                for entry in identity["profile"]["weights"]["files"].values():
                    entry["bytes"] = 100
            identity["arm"] = arm
            if arm == "control":
                identity["train"]["encoding_sha256"] = "9" * 64
                identity["archive"] = "7" * 64
            identities[arm] = identity
        config = compare._profile(identities["base"], panel)
        write(
            source / "campaign.json",
            {
                "id": "pilot",
                "baseline_training_gate_met": True,
                "automatic_start": True,
                "independent_reviewer": {
                    "model": "test/second",
                    "provider": "Test",
                    "route": "test",
                },
                "audit_families": ["dev-A"],
                "generation_profile_sha256": compare.fingerprint(config),
                "code_sha256": "c" * 64,
            },
        )
        write(
            source / "pair.json",
            {
                "kind": "gemma_program_pair",
                "panel_sha256": {"dev": panel},
                "parent": "c" * 40,
                "model": {k: config["weights"][k] for k in ("model", "revision")},
                "holdout_available_to_training": False,
                "inputs": {
                    a: {"encoding_identity": identities[a]["train"]["encoding_sha256"]}
                    for a in ("control", "candidate")
                },
                "exposure": {a: {"updates": 45} for a in ("control", "candidate")},
            },
        )
        provider = Provider(source, identities)

        def metered(intent, directory, *args, **kwargs):
            provider.calls.append(intent["name"])
            receipt = execute(intent, directory, *args, **kwargs)
            if provider.disconnect == intent["name"]:
                raise ConnectionError("lost review response")
            return receipt

        monkeypatch.setattr(gemma_pair_review, "run", metered)
        monkeypatch.setattr(reviewer, "_credential", lambda: "test-only")
        monkeypatch.setattr(reviewer, "_ledger_root", lambda: root / "reservations")
        monkeypatch.setattr(
            reviewer,
            "_client",
            lambda stack, _: stack.enter_context(
                httpx.Client(transport=httpx.MockTransport(provider.respond))
            ),
        )
        monkeypatch.setattr(
            reviewer.runtime,
            "SETTINGS",
            SimpleNamespace(
                OPENROUTER_DAILY_LIMIT_USD=1,
                OPENROUTER_CONVERSATION_LIMIT_USD=1,
                OPENROUTER_MESSAGE_LIMIT_USD=1,
            ),
        )
        clock = Mock(return_value=1000.0)
        local = SimpleNamespace(experiments=SimpleNamespace(root=root / "experiments"))

        def restart():
            return remote_text.RemoteTextService(
                local, None, None, clock=clock, gemma=provider
            )

        app = FastAPI()
        app.include_router(routes.router)
        app.dependency_overrides[routes.require_experiment_access] = lambda: None
        monkeypatch.setattr(routes, "remote_text_service", restart)
        service = restart()
        service.heartbeat()
        return TestClient(app), service, provider, restart

    return create


def start(client, spec=SPEC):
    plan = client.post(BASE + "/plan", json=spec)
    assert plan.status_code == 200, plan.text
    body = {"plan_sha256": plan.json()["plan_sha256"]}
    for _ in range(2):
        response = client.post(BASE + "/pilot/start", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "queued"
    return body


def finish(service):
    for _ in range(15):
        remote_text_supervisor._remote_tick(service)
        state = service.status("pilot")
        if state["status"] == "completed":
            return state
    pytest.fail(str(state))


def test_restart_and_lost_review_reply_preserve_report(setup):
    hashes = []
    for mode in ("continuous", "restart"):
        client, service, provider, restart = setup(mode)
        body = start(client)
        if mode == "restart":
            for _ in range(3):
                remote_text_supervisor._remote_tick(service)
            assert service.status("pilot")["next_step"] == "candidate"
            service = restart()
            provider.disconnect = "review"
            for _ in range(4):
                remote_text_supervisor._remote_tick(service)
            assert service.status("pilot")["billing"] == "pending"
            service = restart()
        state = finish(service)
        assert state == client.get(BASE + "/pilot").json()
        assert state == client.post(BASE + "/pilot/start", json=body).json()
        assert state["result"]["status"] == "regression", state
        assert state["result"]["quality"]["delta"]["losses"] == ["B"]
        assert state["cost_microusd"] == 24
        assert provider.calls == ["control", "candidate", "review", "independent"]
        assert provider.released == ["control", "candidate"]
        report = client.get(BASE + "/pilot/evidence/report")
        assert report.json()["evidence"].keys() == {"base", "control", "candidate"}
        assert report.json()["result"] == state["result"]
        assert hashlib.sha256(report.content).hexdigest() == state["report_sha256"]
        hashes.append(state["report_sha256"])
    assert hashes[0] == hashes[1]


def test_gate_and_pins(setup):
    client, service, provider, _ = setup("blocked")
    source = provider.source
    path = source / "campaign.json"
    original = compare.read(path)
    write(path, dict(original, automatic_start=False, baseline_training_gate_met=False))
    plan = client.post(BASE + "/plan", json=SPEC).json()
    assert plan["plan"]["blockers"] == ["baseline_training_gate_met", "automatic_start"]
    for digest in ("0" * 64, plan["plan_sha256"]):
        assert (
            client.post(BASE + "/pilot/start", json={"plan_sha256": digest}).status_code
            == 409
        )
    write(path, original)
    assert client.post(BASE + "/plan", json=SPEC).status_code == 409
    write(source / "qualification.json", {})
    assert client.post(BASE + "/plan", json=SPEC).status_code == 409
    assert provider.calls == []


def test_unknown_receipt_stop_and_cleanup(setup):
    client, service, provider, restart = setup("unknown")
    start(client)
    provider.disconnect = "control"
    provider.unknown = True
    service.tick("pilot")
    assert client.post(BASE + "/pilot/stop").json()["stop_requested"]
    for _ in range(2):
        assert restart().tick("pilot")["billing"] == "pending"
    provider.unknown = False
    state = finish(restart())
    assert state["result"]["status"] == "stopped"
    assert state["cleanup"]["state"] == "released"
    assert state["cost_microusd"] == 10
    assert provider.released == provider.calls == ["control"]


@pytest.mark.parametrize("reason", ["deadline", "budget", "changed", "archive"])
def test_failed_attempt_never_starts_second_arm(setup, reason):
    client, service, provider, _ = setup(reason)
    start(client, dict(SPEC, max_cost_microusd=10 if reason == "budget" else 50))
    service.tick("pilot")
    if reason == "deadline":
        service.clock.return_value += 70
    elif reason == "changed":
        (provider.source / "rubric.md").write_text("changed")
    elif reason == "archive":
        provider.identities["control"]["archive"] = "invalid"
    state = finish(service)
    assert state["error"].startswith("campaign_gemma_")
    assert provider.released == provider.calls == ["control"]


def test_parallel_ticks_and_release_retry(setup):
    client, service, provider, restart = setup("parallel")
    start(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(lambda _: restart().tick("pilot"), range(2)))
    assert {s["next_step"] for s in states} == {"collect", "release"}
    release = provider.release
    provider.release = Mock(side_effect=ConnectionError())
    assert service.tick("pilot")["status"] == "cleanup_pending"
    assert client.post(BASE + "/pilot/stop").json()["stop_requested"]
    provider.release = release
    state = finish(restart())
    assert state["receipts"]["control"]["released"]
    assert provider.calls == provider.released == ["control"]


def test_reject_unconfigured_executor_and_mismatched_review(setup):
    client, service, provider, _ = setup("unavailable")
    plan = client.post(BASE + "/plan", json=SPEC).json()
    service.gemma = None
    with pytest.raises(ValueError, match="executor_unavailable"):
        service.start("pilot", plan["plan_sha256"])
    assert provider.calls == []
    service.gemma = provider
    start(client)
    for _ in range(7):
        service.tick("pilot")
    directory = service.directory("pilot")
    write(directory / "review/review.json", {})
    state = finish(service)
    assert state["error"] and not state["result"]["activation_authorized"]
    (directory / "report.json").write_text("{}")
    assert client.get(BASE + "/pilot/evidence/report").status_code == 409


def test_reconcile_after_process_abort_without_exception_handler(setup):
    client, service, provider, restart = setup("abort")
    start(client)
    submit = provider.submit

    def abort(intent, directory):
        receipt = submit(intent, directory)
        if intent["name"] == "control":
            raise SystemExit
        return receipt

    provider.submit = abort
    with pytest.raises(SystemExit):
        service.tick("pilot")
    assert restart().status("pilot")["billing"] == "pending"
    assert finish(restart())["result"]["status"] == "regression"
    assert provider.calls == ["control", "candidate", "review", "independent"]


@pytest.mark.parametrize(
    ("failures", "dispute", "expected", "reason"),
    [
        ({}, False, "no_improvement", "insufficient_conversation_gain"),
        ({"base": {"A", "B"}}, False, "no_improvement", "insufficient_gain_vs_control"),
        (
            {"base": {"A", "B"}, "control": {"A", "B"}},
            False,
            "confirmation_required",
            "recovered_independent_families",
        ),
        (
            {"base": {"A", "B"}, "control": {"A", "B"}},
            True,
            "unresolved",
            "decision_review_disagreement",
        ),
        (
            {"base": {"B"}, "candidate": {"B"}},
            False,
            "regression",
            "control_conversations_lost",
        ),
    ],
)
def test_pair_decisions_after_restart_between_reviews(
    setup, failures, dispute, expected, reason
):
    client, service, provider, restart = setup(expected)
    provider.failures = failures
    provider.dispute = dispute
    start(client)
    for _ in range(7):
        service.tick("pilot")
    assert service.status("pilot")["next_step"] == "independent"
    assert provider.requests == [reviewer.MODEL] * 2
    state = finish(restart())
    result = state["result"]
    assert result["status"] == expected, result
    assert reason in result["reasons"]
    assert not result["activation_authorized"]
    matched = expected == "confirmation_required"
    assert result["next_step"] == ("confirmation" if matched else "keep_parent")
    assert (
        result["quality"]["conversations"]
        == result["control_quality"]["conversations"]
        == 2
    )
    sample = ["A", "B"] if failures else ["A"]
    assert result["independent_review"]["sample"] == sample
    assert provider.requests == [reviewer.MODEL] * 2 + ["test/second"] * len(sample)
    assert state["cost_microusd"] == 22 + len(sample)


@pytest.mark.parametrize("change", ["missing", "hash", "identity", "cost", "sample"])
def test_secondary_proof_fails_closed(setup, change):
    client, service, provider, restart = setup(change)
    provider.failures = {"base": {"A", "B"}, "control": {"A", "B"}}
    start(client)
    for _ in range(8):
        service.tick("pilot")
    root = service.directory("pilot")
    target = root / "independent"
    assert service.status("pilot")["next_step"] == "decide"
    if change == "missing":
        (target / "review.json").unlink()
    elif change == "hash":
        data = compare.read(target / "review.json")
        data["bundle_id"] = "0" * 64
        write(target / "review.json", data)
    elif change == "identity":
        receipt = next(p for p in target.glob("*.json") if len(p.stem) == 64)
        write(receipt, dict(compare.read(receipt), model=reviewer.MODEL))
    elif change == "sample":
        packet = root / "blind/independent.json"
        write(packet, dict(compare.read(packet), cases=[]))
    else:
        write(
            target / "progress.json",
            dict(compare.read(target / "progress.json"), usd="0"),
        )
    state = finish(restart())
    assert state["result"]["status"] == "unresolved"
    assert state["result"]["next_step"] == "keep_parent"
    assert len(provider.requests) == 4


def test_reuse_verified_cache_without_charging_new_campaign(setup):
    client, service, first, _ = setup("one")
    start(client)
    first.disconnect = "independent"
    assert finish(service)["cost_microusd"] == 24
    assert len(first.requests) == 4
    client, service, second, _ = setup("two")
    second.review_cache = first.review_cache
    start(client)
    state = finish(service)
    assert state["result"]["status"] == "regression"
    assert state["cost_microusd"] == 20
    assert second.requests == []


def test_same_reviewer_is_rejected_before_start(setup):
    client, _, provider, _ = setup("identical")
    source = provider.source / "campaign.json"
    write(
        source,
        dict(compare.read(source), independent_reviewer=reviewer.PRIMARY.model_dump()),
    )
    assert client.post(BASE + "/plan", json=SPEC).status_code == 409
    assert not provider.calls


def test_sample_expands_whole_families_and_critical_cases():
    families = {"A": "gain", "B": "gain", "C": "audit", "D": "critical", "E": "other"}
    packet = {
        "bundle_id": "a" * 64,
        "cases": [{"id": k, "family_id": v} for k, v in families.items()],
    }
    arms = {
        arm: {"cases": {k: fixtures._campaign_mark() for k in families}}
        for arm in ("base", "control", "candidate")
    }
    arms["control"]["cases"]["A"] = fixtures._campaign_mark("10")
    for value in arms.values():
        value["cases"]["D"] = fixtures._campaign_mark("01", critical=(1,))
    selected = gemma_pair_review.sample(
        packet, {"case_families": families, "arms": arms}, ["audit"]
    )
    assert selected["cases"] == packet["cases"][:4]


def test_incomplete_review_after_timeout_never_rebills(setup, monkeypatch):
    client, service, provider, restart = setup("timeout")
    start(client)
    for _ in range(7):
        service.tick("pilot")
    fetch = Mock(side_effect=httpx.ReadTimeout("no receipt"))
    monkeypatch.setattr(reviewer, "fetch", fetch)
    assert service.tick("pilot")["billing"] == "pending"
    state = finish(restart())
    fetch.assert_called_once()
    assert state["result"]["status"] == "unresolved"
    assert state["result"]["next_step"] == "keep_parent"
    report = client.get(BASE + "/pilot/evidence/report").json()
    assert report["billing"] == "pending"
    assert "independent" not in report["receipts"]
    assert report["cost_microusd"] == 22


def test_deadline_during_review_stops_next_request(setup, monkeypatch):
    client, service, provider, restart = setup("late")
    start(client)
    original = reviewer.fetch

    def slow(*args, **kwargs):
        response = original(*args, **kwargs)
        service.clock.return_value += 1000000
        return response

    monkeypatch.setattr(reviewer, "fetch", slow)
    state = finish(service)
    assert provider.requests == [reviewer.MODEL]
    assert state["result"]["status"] == "campaign_gemma_deadline"
    assert not state["result"]["activation_authorized"]


@pytest.fixture
def pilot(setup, monkeypatch, request):
    mode = getattr(request, "param", None)
    _, service, fake, restart = setup("vast")
    source = fake.source
    policy = dict(
        commit="b" * 40,
        seconds=600,
        collection_reserve_seconds=60,
        max_cost_microusd=8000,
        review_microusd=10000,
        review_seconds=60,
        max_hourly_microusd=5000,
        context=1000,
        max_new_tokens=100,
        system="system",
        seed=42,
        profile=dict(
            name="academy",
            cpu_arch="amd64",
            image="test@sha256:" + "a" * 64,
            duration_minutes=15,
            template_hash="template",
            template_configuration_sha256="d" * 64,
            vm_required=True,
            download_gb=1,
            upload_gb=1,
        ),
        bundles={},
    )
    for arm in ("control", "candidate"):
        path = source / (arm + ".zip")
        path.write_bytes(arm.encode())
        policy["bundles"][arm] = vast.file_fingerprint(path)
    profile = fake.identities["base"]["profile"]
    policy.update(
        {k: profile[k] for k in ("context", "max_new_tokens", "system", "seed")}
    )
    weights = profile["weights"]
    write(source / "weights.json", weights)
    policy["weights_sha256"] = vast.file_fingerprint(source / "weights.json")
    if mode:
        policy["probe_sha256"] = compare.fingerprint(
            dict(target="literal", decision="competence_v1")
        )
        (source / "nf4").mkdir()
        write(source / "nf4/weights.json", weights)

        def rules(turns):
            return [[dict(skill="literal", exact=q, input_ok=True)] for q in turns]

        pair = compare.read(source / "pair.json")
        dev = {
            c["id"]: dict(
                criteria=rules(c["turns"]),
                family_id=c["family_id"],
                new_names=["mock"],
                construction=c["id"],
            )
            for c in compare.read(source / "dev.json")
        }
        pair.update(
            focus="literal",
            competence=dict(
                target="literal",
                dev=dev,
                min_gain=1,
                max_microusd=30000,
                max_supervised_token_difference="0.05",
            ),
        )
        for exposure in pair["exposure"].values():
            exposure["supervised_tokens"] = 100
        write(source / "pair.json", pair)
        write(
            source / "nf4/campaign.json",
            dict(target="literal", decision="competence_v1"),
        )
        questions = [[f"q{i}{j}" for j in range(3)] for i in range(8)]
        cases = [
            dict(turns=row, expected=row, family_id=str(i), criteria=rules(row))
            for i, row in enumerate(questions)
        ]
        if mode == "unresolved":
            cases[0]["criteria"][0][0]["input_ok"] = None
        monkeypatch.setattr(
            vast.baseline,
            "prepare",
            lambda *_: (cases, {"run_id": "probe", "questions": questions}),
        )
    write(
        source / "campaign.json",
        dict(
            compare.read(source / "campaign.json"),
            vast=policy,
            baseline_training_gate_met=not mode,
        ),
    )
    monkeypatch.setenv("ACADEMY_GEMMA_SSH_CONFIG", "/test/ssh")
    monkeypatch.setattr(vast.lease, "_checkout", lambda _: (source, True))
    monkeypatch.setattr(vast.lease, "_check_code", Mock())
    monkeypatch.setattr(vast.lease, "qualify", Mock())
    monkeypatch.setattr(
        vast.worker,
        "validate",
        lambda cfg, **kw: dict(
            run_id=cfg["program_arm"],
            identity=fake.identities[cfg["program_arm"]]["train"],
        ),
    )
    records = {}
    plans = {}
    events = []
    rental = Mock()
    rental._service.return_value = nullcontext(rental)
    rental._plan.side_effect = plans.__getitem__
    rental.journal.record.side_effect = records.__getitem__
    rental.reconcile.side_effect = records.__getitem__
    guard = Mock(return_value={"host": {}})

    def quote(env, profile, path, campaign, *args, weights_bytes, history):
        arm = path.parent.name
        expected_bytes = sum(item["bytes"] for item in weights["files"].values())
        assert weights_bytes == (0 if arm == "probe" else expected_bytes)
        if arm == "control" and path.stem == "quote-0":
            raise ValueError("rental_plan_expired")
        plans[arm] = SimpleNamespace(
            plan_id=arm,
            checksum=arm,
            finish_policy="destroy",
            assessment=SimpleNamespace(offer={"host_id": 1, "machine_id": 2}),
            expires_at=vast.now() + timedelta(seconds=30),
        )
        records[arm] = SimpleNamespace(state="planned", instance_id=None)
        return dict(plan_id=arm, plan_sha256=arm)

    monkeypatch.setattr(vast.vast_quote, "save_plan", quote)

    def create(arm):
        events.append("create-" + arm)
        records[arm] = SimpleNamespace(state="running", instance_id=len(records))
        if arm == "control":
            raise ConnectionError("lost create response")

    rental.create.side_effect = create
    rental.validate.side_effect = lambda plan_id, **kw: dict(
        instance_id=records[plan_id].instance_id,
        estimated_microusd=6000,
        max_upload_bytes=1000,
        commit=policy["commit"],
    )
    rental._release_pin.side_effect = lambda plan, campaign: dict(
        instance_id=records[plan.plan_id].instance_id, commit=policy["commit"]
    )

    def cleanup(plan_id, **kw):
        events.append("close-" + plan_id)
        return dict(state="destroyed", instance_id=records[plan_id].instance_id)

    rental.cleanup.side_effect = cleanup
    rental.cost.return_value = {
        "billing_status": "provisional",
        "billed_microusd": 5000,
    }

    def train(host, manifest, bundle, output):
        arm = manifest["run_id"]
        events.append("collect-" + arm)
        (output / "train.zip").write_bytes(arm.encode())
        receipt = fake.identities[arm]["adapter"]
        write(output / "train-intent.json", dict(run_id=arm, stage="train", attempt=2))
        result = dict(
            run_id=arm, supervisor=dict(attempt=2), complete=True, status="succeeded"
        )
        write(
            output / "train-verified.json",
            dict(
                archive=vast.file_fingerprint(output / "train.zip"),
                receipt=receipt,
                result=result,
            ),
        )
        return 2, receipt

    def generate(payload):
        arm = payload["run_id"]
        assert bool(payload.get("candidate_only")) == (arm == "candidate")
        assert "credentials" not in payload and "guard" not in payload
        data = {
            k: profile[k] for k in ("runtime", "gpu", "python", "evaluator", "worker")
        }
        for name in ["base", "candidate"] if arm == "control" else ["candidate"]:
            data[name] = [
                [dict(user=q, answer=q, cutoff=False) for q in questions]
                for questions in payload["questions"]
            ]
        if arm == "probe":
            events.append("probe")
            data["base"] = data.pop("candidate")
            if mode == "gap":
                for row in data["base"][:2]:
                    row[-1]["answer"] = "?"
            if mode == "truncated":
                data["base"][0][0]["cutoff"] = True
        if arm == "candidate":
            data["candidate"][1][-1]["answer"] = "?"
        payload.pop("recover_only")
        return {
            "request_sha256": compare.fingerprint(payload),
            "data": data,
            "sha256": compare.fingerprint(data),
            "complete": True,
        }

    monkeypatch.setattr(
        vast.worker, "_owned_host", lambda *_: SimpleNamespace(generate=generate)
    )
    monkeypatch.setattr(vast.worker, "train", train)
    monkeypatch.setattr(
        vast.worker,
        "pinned_source_checksum",
        lambda _, name: profile["worker" if "training_worker" in name else "evaluator"],
    )

    def recreate():
        svc = restart()
        executor = vast.VastExecutor(
            rental, source.parent, guard=guard, clock=svc.clock
        )
        executor._launch = executor._background
        svc.gemma = executor
        return svc

    service = recreate()
    plan = service.plan(
        remote_text.remote_gemma.GemmaSpec(
            **dict(SPEC, max_seconds=1800, max_cost_microusd=40000)
        )
    )
    digest = plan["plan_sha256"]
    monkeypatch.setenv("ACADEMY_GEMMA_APPROVED_PLAN", digest)
    return SimpleNamespace(
        mode=mode,
        service=service,
        restart=recreate,
        rental=rental,
        events=events,
        guard=guard,
        digest=digest,
        root=service.directory("pilot"),
        fake=fake,
    )


def test_vast_pair_reconciles_then_collects_and_reviews(pilot):
    service = pilot.service
    service.start("pilot", pilot.digest)
    assert service.tick("pilot")["billing"] == "pending"
    assert pilot.restart().tick("pilot")["next_step"] == "collect"
    assert pilot.restart().tick("pilot")["next_step"] == "collect"
    state = finish(pilot.restart())
    assert pilot.events == [
        "create-control",
        "collect-control",
        "collect-candidate",
        "close-control",
    ], state
    assert state["result"]["status"] == "regression", state["result"]
    assert state["billing"] == "provisional"
    assert state["reserved_microusd"] == 8004
    assert state["cost_microusd"] == 5004
    assert state["receipts"]["control"]["runs"]["candidate"]["run_id"] == "candidate"
    assert pilot.rental.create.call_count == 1
    assert pilot.rental.authorize_prepared_cleanup.call_count == 1


@pytest.mark.parametrize("reason", ["approval", "guard", "reserve", "bundle"])
def test_vast_denied_before_creation(pilot, monkeypatch, reason):
    service = pilot.service
    if reason == "approval":
        monkeypatch.delenv("ACADEMY_GEMMA_APPROVED_PLAN")
    elif reason == "guard":
        pilot.guard.side_effect = ValueError("campaign_gemma_guard_unconfirmed")
    elif reason == "reserve":
        with pytest.raises(ValueError, match="reserve"):
            vast._check_limits(service.status("pilot")["plan"]["vast"], 1800, 17999, 2)
        return
    else:
        (pilot.fake.source / "candidate.zip").write_bytes(b"changed")
    with pytest.raises(ValueError, match="campaign_gemma"):
        service.start("pilot", pilot.digest)
    pilot.rental.create.assert_not_called()


@pytest.mark.parametrize("failure", ["control", "candidate", "sandbox", "stop"])
def test_vast_failed_arm_still_closes_and_preserves_pending_bill(
    pilot, monkeypatch, failure
):
    service = pilot.service
    service.start("pilot", pilot.digest)
    service.tick("pilot")
    service.tick("pilot")
    if failure == "sandbox":
        vast.lease.qualify.side_effect = ValueError("bad sandbox")
    if failure == "stop":
        service.stop("pilot")
        pilot.rental._release_pin.return_value = None
        pilot.rental._release_pin.side_effect = None
        pilot.rental._observe_closed.return_value = True
    service.tick("pilot")
    if failure in ("control", "candidate"):
        archive = pilot.root / "vast" / failure / "train.zip"
        archive.write_bytes(b"bad")
        restarted = pilot.restart()
        for _ in range(3):
            restarted.tick("pilot")
        assert (
            restarted.status("pilot")["error"] == "campaign_gemma_preservation_required"
        )
        pilot.rental.cleanup.assert_not_called()
        assert not (pilot.root / "vast/control/release-intent.json").exists()
        archive.write_bytes(failure.encode())
    pilot.rental.cost.return_value = {
        "billing_status": "pending",
        "billed_microusd": None,
    }
    state = finish(pilot.restart())
    assert state["billing"] == "pending"
    assert state["cleanup"]["state"] == "released"
    assert state["cost_microusd"] == 0 and state["reserved_microusd"] == 8000
    assert not state["result"]["activation_authorized"]
    assert pilot.rental.create.call_count == 1 and not pilot.fake.requests
    if failure == "stop":
        assert pilot.guard.call_args.args[0] == "close"
    else:
        pilot.rental.cleanup.assert_called_once()


def test_nf4_runtime_binding(tmp_path):
    root = tmp_path / "measurement"
    root.mkdir()
    data = dict(
        runtime={"torch": "fixture"},
        python="3.14",
        gpu="mock",
        worker="worker",
        evaluator="eval",
    )
    config = dict(data, seed=17)
    policy = dict(generation_binding="nf4_runtime_v1", probe_sha256="probe")
    write(
        root / "generation-reply.json",
        dict(data=data, complete=True, request_sha256="request"),
    )
    write(
        root / "result.json",
        dict(
            manifest_sha256="probe",
            gap_confirmed=True,
            request_sha256="request",
            generation_sha256=compare.fingerprint(data),
        ),
    )
    digest = vast.controller.generation_digest(tmp_path, policy, config)
    assert digest == compare.fingerprint(
        dict(seed=17, worker="worker", evaluator="eval")
    )
    for key in data:
        with pytest.raises(ValueError, match="runtime_changed"):
            vast.controller.generation_digest(
                tmp_path, policy, {**config, key: "different"}
            )


def test_guard_binds_confirmation_to_request(monkeypatch):
    monkeypatch.setenv("ACADEMY_GEMMA_GUARD", "/trusted/guard")
    monkeypatch.setattr(vast.secrets, "token_hex", lambda _: "fresh")
    request = {"nonce": "fresh", "action": "arm", "assignment": {"limit": 2}}
    reply = dict(
        request_sha256=vast.fingerprint(request), independent=True, confirmed=True
    )
    run = Mock(return_value=SimpleNamespace(stdout=json.dumps(reply)))
    monkeypatch.setattr(vast.subprocess, "run", run)
    assert vast._guard("arm", {"limit": 2}) == reply
    assert "VAST_API_KEY" not in run.call_args.kwargs["env"]
    with pytest.raises(ValueError, match="unconfirmed"):
        vast._guard("arm", {"limit": 3})


@pytest.mark.parametrize("reason", ["revoked", "offline", "overrun"])
def test_vast_guarded_exit_after_controller_loss(pilot, monkeypatch, reason):
    service = pilot.service
    service.start("pilot", pilot.digest)
    service.tick("pilot")
    resumed = pilot.restart()
    if reason == "revoked":
        monkeypatch.delenv("ACADEMY_GEMMA_APPROVED_PLAN")
    if reason == "offline":
        resumed.clock.return_value += 1900
    if reason == "overrun":
        pilot.rental.cost.return_value = {
            "billing_status": "provisional",
            "billed_microusd": 8100,
        }
    else:
        pilot.rental._release_pin.side_effect = None
        pilot.rental._release_pin.return_value = None
        pilot.rental._observe_closed.side_effect = [False, True]
    state = finish(resumed)
    assert state["cleanup"]["state"] == "released"
    assert pilot.rental.create.call_count == 1 and not pilot.fake.requests
    assert (
        state["result"]["status"]
        == {
            "revoked": "campaign_gemma_vast_not_approved",
            "offline": "campaign_gemma_deadline",
            "overrun": "campaign_gemma_budget_exceeded",
        }[reason]
    )
    if reason != "overrun":
        assert pilot.rental._observe_closed.call_count == 2
        assert "collect-control" not in pilot.events


def test_vast_late_charge_is_reconciled_without_repeating_cleanup(pilot):
    settled = {"billing_status": "provisional", "billed_microusd": 5000}
    pilot.rental.cost.side_effect = [
        {"billing_status": "pending", "billed_microusd": None},
        settled,
        settled,
    ]
    pilot.service.start("pilot", pilot.digest)
    state = finish(pilot.service)
    assert state["billing"] == "provisional" and state["cost_microusd"] == 5004
    assert pilot.rental.cost.call_count == 2 and pilot.rental.cleanup.call_count == 1


@pytest.mark.parametrize("reason", ["lost", "ok", "timeout", "guard", "stop"])
def test_probe_single_lease(pilot, monkeypatch, tmp_path, reason):
    from venom_module_academy.services.training_experiments import (
        gemma_vast_probe as probe,
    )

    root = tmp_path / "nf4"
    root.mkdir()
    policy = compare.read(pilot.root / "state.json")["plan"]["vast"]
    policy.update(seconds=3600, max_cost_microusd=666666)
    monkeypatch.setattr(probe, "policy_for", lambda *_: policy)
    monkeypatch.setattr(vast.vast_quote, "ssh_profile", Mock())
    monkeypatch.setattr(
        vast.worker,
        "sha256",
        lambda _: pilot.fake.identities["base"]["profile"]["evaluator"],
    )
    measure = Mock()
    monkeypatch.setattr(probe.baseline, "measure", measure)
    monkeypatch.setattr(probe, "report", lambda *args: args[-1])
    create = pilot.rental.create.side_effect

    def start(plan):
        create(plan)
        if reason == "lost":
            raise ConnectionError
        if reason == "stop":
            (root / "stop.json").touch()

    pilot.rental.create.side_effect = start
    if reason == "guard":
        pilot.guard.side_effect = ValueError("unconfirmed")
    if reason == "timeout":
        measure.side_effect = TimeoutError

    def execute():
        return probe.run(pilot.restart().gemma, root, pilot.digest, policy["commit"])

    if reason == "ok":
        assert execute()["billed_microusd"] == 5000
    else:
        with pytest.raises(TimeoutError if reason == "timeout" else ValueError):
            execute()
    if reason == "guard":
        assert not pilot.events
        return
    execute()
    assert pilot.events == ["create-probe", "close-probe"]
    assert measure.call_count == int(reason in ("timeout", "ok"))


@pytest.mark.parametrize(
    "pilot", ["gap", "no_gap", "truncated", "unresolved"], indirect=True
)
def test_one_lease_nf4_branch(pilot):
    pilot.service.start("pilot", pilot.digest)
    state = finish(pilot.service)
    arms = ["collect-control", "collect-candidate"] if pilot.mode == "gap" else []
    assert pilot.events == ["create-control", "probe", *arms, "close-control"], state
    if pilot.mode == "unresolved":
        assert state["result"]["status"] == "unresolved"
    if pilot.mode == "no_gap":
        assert state["result"]["status"] == "gap_not_confirmed"
        report = json.loads((pilot.root / "report.json").read_text())
        assert not report["lease_accounting"]["eligible_for_history"]
    if pilot.mode == "gap":
        assert state["result"]["status"] == "regression"
        assert (
            state["result"]["competence"]["arms"]["candidate"]["skills"]["literal"][
                "passed"
            ]
            == 3
        )
    else:
        assert "review" not in state["receipts"]


@pytest.mark.parametrize("pilot", ["gap"], indirect=True)
@pytest.mark.parametrize("stage", ["nf4", "control.train", "candidate.train"])
def test_late_work_releases_one_lease_without_review(pilot, monkeypatch, stage):
    # Inject a missed stage deadline while preserving the original lease.
    original = vast._latest_starts

    def delayed(directory, output, plan, deadline):
        return original(directory, output, {"required_seconds": {stage: 601}}, deadline)

    monkeypatch.setattr(vast, "_latest_starts", delayed)
    pilot.service.start("pilot", pilot.digest)
    pilot.service.tick("pilot")
    state = finish(pilot.restart())
    assert state["result"]["status"] == "campaign_gemma_window_exhausted"
    assert state["cleanup"]["state"] == "released"
    assert pilot.events.count("create-control") == 1
    assert pilot.events[-1] == "close-control"
    assert "collect-candidate" not in pilot.events
    assert ("collect-control" in pilot.events) == (stage == "candidate.train")
    assert ("probe" in pilot.events) == (stage != "nf4")
    assert not pilot.fake.requests
    report = compare.read(pilot.root / "report.json")
    assert report["window_stop"]["stage"] == stage


def test_recover_existing_intent_does_not_reserve_work_twice(tmp_path):
    output = tmp_path / "vast/control"
    output.mkdir(parents=True)
    (output / "train-intent.json").touch()
    plan = {"required_seconds": {"control.train": 500, "control.dev": 300}}
    assert vast._latest_starts(tmp_path, output, plan, 600) == {"control.dev": 300}


def test_resume_between_arms(pilot, monkeypatch):
    pilot.service.start("pilot", pilot.digest)
    pilot.service.tick("pilot")
    pilot.service.tick("pilot")
    with monkeypatch.context() as patch:
        patch.setattr(pilot.service.gemma, "_verify_arm", Mock(side_effect=SystemExit))
        with pytest.raises(SystemExit):
            pilot.service.tick("pilot")
    state = finish(pilot.restart())
    assert pilot.events == [
        "create-control",
        "collect-control",
        "collect-candidate",
        "close-control",
    ], state
    assert pilot.rental.authorize_prepared_cleanup.call_count == 1


def test_stop_before_candidate(pilot, monkeypatch):
    original = vast.worker.train

    def stop_after_train(*args):
        result = original(*args)
        write(pilot.root / "stop.json", {"requested_at": 0})
        return result

    monkeypatch.setattr(vast.worker, "train", stop_after_train)
    pilot.service.start("pilot", pilot.digest)
    state = finish(pilot.service)
    assert pilot.events == ["create-control", "collect-control", "close-control"], state


def test_combined_transfer_budget():
    weights = {"files": {"model": {"bytes": 1000000000}}}
    profile = SimpleNamespace(download_gb=1, upload_gb=1)
    assert (
        vast._transfer_budget(weights, 999999999, 1, profile)["weights_bytes"]
        == 1000000000
    )
    with pytest.raises(ValueError, match="transfer_limit"):
        vast._transfer_budget(weights, 999999999, 2, profile)
    weights["files"]["model"]["bytes"] += 1
    with pytest.raises(ValueError, match="transfer_limit"):
        vast._transfer_budget(weights, 1, 2, profile)


def test_stage_pins_and_default_local_guard(pilot):
    from venom_module_academy.services.training_experiments.gemma_vast_local import (
        STAGING_FILES,
    )

    executor = vast.VastExecutor(pilot.rental, pilot.root)
    guard = executor._guard_for(pilot.root)
    assert guard.run_root == pilot.root
    stage = guard.stage
    stage.mkdir()
    for name in STAGING_FILES:
        (stage / name).write_bytes(name.encode())
    (stage / "bootstrap.sh").write_bytes(
        (
            Path(vast.worker.__file__).parents[1]
            / "remote_training_host/gemma_bootstrap.sh"
        ).read_bytes()
    )
    hashes = {name: vast.file_fingerprint(stage / name) for name in STAGING_FILES}
    policy = dict(
        staging_sha256=vast.fingerprint(hashes), weights_sha256=hashes["weights.json"]
    )
    assert vast._check_stage(stage, policy) == sum(
        path.stat().st_size for path in stage.iterdir()
    )
    (stage / "uv").write_bytes(b"changed")
    with pytest.raises(ValueError, match="staging_changed"):
        vast._check_stage(stage, policy)
    pilot.rental.create.assert_not_called()


def test_transfer_measurements_after_reconnect(pilot):
    pilot.service.start("pilot", pilot.digest)
    pilot.service.tick("pilot")
    log = pilot.root / "control.log"
    rows = [
        dict(stage="upload-start", payload_bytes=11),
        dict(stage="weights-progress", downloaded_bytes=25),
        dict(stage="weights-chunk", downloaded_bytes=30),
        dict(stage="upload-start", payload_bytes=11),
        dict(stage="weights-verified", downloaded_bytes=70, reused_bytes=30),
    ]
    log.write_text("".join(json.dumps(row) + chr(10) for row in rows))
    finish(pilot.service)
    report = compare.read(pilot.root / "report.json")
    assert report["transfer_observed"] == dict(
        bootstrap_uploads=2,
        staging_planned_bytes=22,
        downloaded_bytes=100,
        last_reused_bytes=30,
    )
    log.write_text("{")
    assert vast.controller._transfer_observed(pilot.root) is None


def test_repair_ssh_on_bound_host(pilot, monkeypatch):
    from venom_module_academy.services.training_experiments import (
        gemma_supervision as supervision,
    )

    def request(supervisor):
        supervision.command(pilot.root, "repair")
        return original(supervisor)

    original = supervision.Supervisor._requested
    monkeypatch.setattr(supervision.Supervisor, "_requested", request)
    monkeypatch.setattr(vast.lease, "check_prepared", Mock())
    vast.lease.qualify.side_effect = [supervision.Recoverable("ssh_lost"), None]
    pilot.service.start("pilot", pilot.digest)
    state = finish(pilot.service)
    assert state["result"]["status"] == "regression"
    assert pilot.events == [
        "create-control",
        "collect-control",
        "collect-candidate",
        "close-control",
    ]
    assert vast.lease.qualify.call_count == 2
    assert (pilot.root / "supervision/repair-qualify.json").exists()


def test_dev96_blind_routing_and_restart(tmp_path):
    families = dict(
        A="audit", B="same", C="same", D="uncertain", E="clean1", F="clean2", G="mixed"
    )
    labels = ["candidate", "base", "control"]
    packet = {
        "bundle_id": "a" * 64,
        "cases": [
            {
                "id": cid,
                "family_id": family,
                "criteria": [[{"skill": "literal", "exact": "ok"}]],
                "answers": [
                    [{"text": "other" if cid == "D" and label == "base" else "ok"}]
                    for label in labels
                ],
            }
            for cid, family in families.items()
        ],
    }
    arms = {
        label: {
            "cases": {
                cid: {
                    "pass": "0"
                    if cid == "B" or (cid == "G" and label == "candidate")
                    else "1",
                    "critical": [],
                }
                for cid in families
            }
        }
        for label in labels
    }
    comparison = {"case_families": families, "arms": arms}
    mapping = {cid: labels for cid in families}
    plan = {
        "competence": {"target": gemma_pair_review.dev96.TARGET},
        "audit_families": ["audit"],
        "rubric_sha256": "b" * 64,
        "independent_reviewer": {
            **reviewer.PRIMARY.model_dump(),
            "model": "test/second",
        },
    }
    blind = tmp_path / "blind"
    blind.mkdir()
    (blind / "key.json").write_text(json.dumps({"mapping": mapping}))
    (blind / "reviewer.json").write_text(json.dumps(packet))
    state = {"plan": plan}
    intent = gemma_pair_review.prepare(tmp_path, state, "independent", comparison)
    selected, report = gemma_pair_review.route(packet, comparison, ["audit"], mapping)
    assert json.loads((blind / "independent.json").read_text()) == selected
    assert intent["packet_sha256"] == gemma_pair_review.compare.fingerprint(selected)
    assert report["control_family"] in {"clean1", "clean2"}
    assert len(selected["cases"]) == 6 and selected["cases"][:4] == packet["cases"][:4]
    assert [(f["case_id"], f["variant"], f["reason"]) for f in report["flags"]] == [
        ("B", i, "rejected") for i in (1, 2, 3)
    ] + [("D", 2, "contradiction"), ("G", 1, "rejected")]
    assert (
        gemma_pair_review.prepare(tmp_path, state, "independent", comparison) == intent
    )
    assert intent["routing_version"] == 1
    state["intents"] = {"independent": intent}
    (blind / "routing.json").write_text("{}")
    with pytest.raises(ValueError, match="sample_changed"):
        gemma_pair_review.evaluate(tmp_path, state, comparison, tmp_path, {})


def test_dev96_missing_or_inconclusive_turns():
    select = gemma_pair_review.disputed_turns
    rows = [{"text": "ok"}, {"text": "ok", "truncated": True}]
    assert select(rows, [[], []], None) == {1: "missing", 2: "missing"}
    assert select(rows, [[], []], {"pass": "11", "critical": []}) == {
        1: "unconfirmed",
        2: "unresolved",
    }
    with pytest.raises(ValueError, match="criteria_missing"):
        select(rows, [], None)
