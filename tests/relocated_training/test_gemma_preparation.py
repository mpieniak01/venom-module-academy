"""One preparation job with synthetic panels, receipts, budgets and recovery."""

import json
import os
import shutil
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import pytest
from venom_module_academy.services.training_experiments import gemma_preparation as job
from .test_gemma_process_qualification import (
    archive,
    cases,
    stage_archives,
    mark_provider,
    write,
)
from . import test_gemma_parallel_review as parallel

review_stub = parallel.stub

r = job.r


def source(tmp_path):
    directory = tmp_path / "experiments/remote-text/sample"
    root = job.controller.inputs(directory)
    write(root / "dev.json", list(cases("dev", 8)))
    write(root / "nf4/dev.json", list(cases("probe", 2)))
    write(
        root / "campaign.json",
        dict(
            id=root.name,
            selective_review=True,
            independent_reviewer=r.ARCHIVE_MINI.model_dump(),
        ),
    )
    (root / "rubric.md").write_text(r.ISOLATED + " test")
    return directory, root


def populate(root):
    archives = [archive(root, n) for n in ("one", "two")]
    stage_archives(root, archives)
    mark_provider(archives)
    (root / "panels").mkdir()
    for folder, *_ in archives:
        shutil.copytree(folder, root / "panels" / folder.name)
    write(root / "preparation.json", dict(panels=["one", "two"], limit_usd="0.12"))
    cache = r.ReviewCache(root / "qualification/cache")
    for folder, _, first, second in archives:
        for directory in [first, second]:
            for path in directory.glob("*.json"):
                cache.write(path.stem, "test", job.read(path))
    return cache, archives


def break_one(cache, archives):
    folder, path, first, _ = archives[0]
    panel, digest = job.proc.review.compare.read_panel(folder / "panel.json")
    rubric = path.read_text()
    _, _, selected, _ = job.proc._route(
        job.read(folder / "reviewer.json"), panel, digest, rubric, first, {}
    )
    for case in r.review_cases(selected["cases"], rubric):
        token = r.digest(r.request(case, rubric, profile=r.ARCHIVE_MINI))
        old, _ = cache.read(token)
        if all(x["verdict"] == "pass" for x in json.loads(old["content"])["turns"]):
            cache._path(token).unlink()
            strict = r.digest(
                r.request(r.exact_turns(case), rubric, profile=r.ARCHIVE_MINI)
            )
            cache.write(
                strict, "test", dict(old, finish="length", content=None, cost="0.001")
            )
            return strict
    raise AssertionError


def test_recover(tmp_path, review_stub, monkeypatch):
    directory, root = source(tmp_path)
    cache, archives = populate(root)
    key = break_one(cache, archives)
    first = job.prepare(directory)
    assert first["decision"] == "decision_required", first["blockers"]
    assert first["missing"][0]["replaces"] == key
    assert first["panels"][0]["ceiling"] == 72
    job.prepare(directory, "pause")
    assert job.prepare(directory)["stage"] == "paused"
    review_stub.profile = r.ARCHIVE_MINI
    save = job._save

    def crash(home, state, stage, action):
        if stage == "reconcile":
            raise SystemExit
        save(home, state, stage, action)

    monkeypatch.setattr(job, "_save", crash)
    with pytest.raises(SystemExit):
        job.prepare(directory, "resume", grant=first["review_plan_sha256"])
    assert job.prepare(directory, "status")["stage"] == "dispatch"
    monkeypatch.setattr(job, "_save", save)
    # Simulate the cached payment lagging behind the settled per-request ledger.
    supplement = r.ReviewCache(root.parent / ".preparation" / root.name / "supplement")
    token = first["missing"][0]["request"]
    _, owner = supplement.read(token)
    supplement.write(token, owner, dict(state="pending", reserved="0.01"))
    for _ in range(2):
        result = job.prepare(directory, "resume")
        assert result["missing"] == [], result
        assert [x["confirmed"] for x in result["panels"]] == [72, 72]
        assert result["qualification_cost"]["spent_usd"] == "0.001187"
        assert result["decision"] == "no_go"  # no execution bundles, stub identifiers
    assert review_stub.calls == [first["missing"][0]["request"]]


def test_pending(tmp_path, review_stub):
    directory, root = source(tmp_path)
    cache, archives = populate(root)
    break_one(cache, archives)
    review_stub.profile = r.ARCHIVE_MINI
    review_stub.timeout = True
    grant = job.prepare(directory)["review_plan_sha256"]
    for _ in range(2):
        result = job.prepare(directory, grant=grant)
        assert "uncertain_charge" in result["blockers"]
        assert result["qualification_cost"]["pending"] == 1
        assert "review_plan_sha256" not in result
    assert len(review_stub.calls) == 1


def test_budget_and_broken_receipt(tmp_path):
    directory, root = source(tmp_path)
    cache, archives = populate(root)
    key = break_one(cache, archives)
    write(root / "preparation.json", dict(panels=["one", "two"], limit_usd="0.001"))
    state = job.prepare(directory)
    assert "qualification_limit" in state["blockers"] and state["decision"] == "no_go"
    write(cache._path(key), {})
    assert "reconcile_receipt" in job.prepare(directory)["blockers"]


def test_receipt_identity(tmp_path):
    directory, root = source(tmp_path)
    cache, archives = populate(root)
    key = break_one(cache, archives)
    row = cache.read(key)[0]
    duplicate = r.ReviewCache(root.parent / ".preparation" / root.name / "supplement")
    duplicate.write(key, "other", row)
    assert job.prepare(directory)["qualification_cost"]["spent_usd"] == "0.001"
    duplicate.write(key, "other", dict(row, cost="0"))
    assert "receipt_conflict" in job.prepare(directory)["blockers"]


@pytest.mark.parametrize(
    "history,skill,value,text,bad",
    [
        (
            [
                "Zapowiedz planowane malowanie ścian.",
                "Dodaj termin we wtorek.",
                "Dodaj wieczór.",
            ],
            "message",
            "malowanie",
            "Planujemy malowanie ścian we wtorek wieczorem.",
            [
                "Wykonano malowanie ścian we wtorek wieczorem.",
                "Planujemy malowanie ścian w środę wieczorem.",
            ],
        ),
        (
            [
                "Poleć odważyć 26 g piasku.",
                "Dopisz prośbę o zapis wyniku.",
                "Dodaj datę do wpisu.",
            ],
            "retention",
            "26 g",
            "Odważ 26 g piasku i zapisz wynik z datą.",
            [
                "Odważ 26 g mąki i zapisz wynik z datą.",
                "Odważ 27 g piasku i zapisz wynik z datą.",
                "Odważ 26 g piasku i zapisz wynik.",
            ],
        ),
    ],
)
def test_evidence(history, skill, value, text, bad):
    rules = [dict(skill=skill, input_ok=True, accept=[value])]
    check = job.proc.evidence.positive_instruction
    assert check(history, text, rules)
    for wrong in bad:
        assert not check(history, wrong, rules)
    assert not check([*history, "Zmień wymagania."], text, rules)


def test_sealed_plan(tmp_path, monkeypatch):
    if not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"):
        pytest.skip("local execution manifests")
    original = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    directory, root = source(tmp_path)
    for name in (*job.INPUTS, "control.zip", "candidate.zip"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original / name, root / name)
    shutil.copytree(original / "staging", root / "staging")
    write(
        root / "request.json",
        dict(job.read(original / "request.json"), campaign_id=root.name),
    )
    campaign = dict(
        job.read(original / "campaign.json"),
        id=root.name,
        offer_expires_at="2099-01-01T00:00:00+00:00",
        vast=job.read(original / "prelaunch-53.json")["proposed_vast"],
    )
    write(root / "campaign.json", campaign)
    populate(root)
    monkeypatch.setattr(
        job.controller.reviews, "provider_limits", lambda plan: dict(blockers=[])
    )
    for _ in range(2):
        state = job.prepare(directory)
        assert state["decision"] == "ready_for_approval", state["blockers"]
        assert state["economics"]["total_microusd"] == 1042942
        assert not state["automatic_start"]
    revision = root.parent / state["package"]
    spec = job.controller.GemmaSpec.model_validate(job.read(revision / "request.json"))
    plan = job.controller.plan(directory.parent / revision.name, spec)
    assert job.controller.fingerprint(plan) == state["plan_sha256"]
    assert not job.read(revision / "campaign.json")["automatic_start"]
    from venom_module_academy.services.training_experiments.remote_text import (
        RemoteTextService,
    )

    local = SimpleNamespace(experiments=SimpleNamespace(root=directory.parent.parent))
    service = RemoteTextService(
        local, SimpleNamespace(), lambda *_: None, gemma=SimpleNamespace()
    )
    service.heartbeat()
    with pytest.raises(ValueError, match="campaign_plan_changed"):
        service.start(revision.name, "f" * 64)
    with monkeypatch.context() as blocked:
        blocked.setattr(
            job.controller.reviews,
            "provider_limits",
            lambda plan: dict(blockers=["daily"]),
        )
        with pytest.raises(ValueError, match="campaign_gemma_review_provider_limit"):
            service.start(revision.name, state["plan_sha256"])
    with monkeypatch.context() as expired:
        expired.setattr(
            service,
            "clock",
            lambda: datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp(),
        )
        service.heartbeat()
        with pytest.raises(ValueError, match="campaign_gemma_offer_expired"):
            service.start(revision.name, state["plan_sha256"])
    service.heartbeat()
    assert service.start(revision.name, state["plan_sha256"])["status"] == "queued"
    (revision / "panels/0/reference.json").unlink()
    assert job.prepare(directory)["decision"] == "no_go"


def test_v7_replay_and_unreachable_threshold(tmp_path, monkeypatch, review_stub):
    if not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"):
        pytest.skip("local v7 receipts")
    original = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    panels, folder, _ = job._discover(original)
    directory = tmp_path / "experiments/remote-text" / original.name
    root = job.controller.inputs(directory)
    for name in ("campaign.json", "rubric.md", "dev.json", "nf4/dev.json"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original / name, root / name)
    shutil.copytree(folder / "cache", root / folder.name / "cache")
    shutil.copyfile(
        folder / "qualification-result.json",
        root / folder.name / "qualification-result.json",
    )
    for folder in panels:
        shutil.copytree(folder, root / "generalization-offline" / folder.name)
    with monkeypatch.context() as previous:
        previous.setattr(job.proc.evidence, "positive_instruction", lambda *_: None)
        baseline = job.prepare(directory)
        assert [x["confirmed"] for x in baseline["panels"]] == [70, 67]
        assert "threshold_unreachable" in baseline["blockers"]
        assert "review_plan_sha256" not in baseline
    # Invalidate the checkpoint after switching back from the stub policy.
    home = root.parent / ".preparation" / root.name
    (home / ("dev96-" + baseline["revision"][:26] + ".json")).unlink()
    state = job.prepare(directory, "resume")
    assert [x["confirmed"] for x in state["panels"]] == [70, 72]
    assert all(
        x["ceiling"] == 72 and not x["metrics"]["wrong"] for x in state["panels"]
    )
    assert state["qualification_cost"]["receipts"] == 97
    assert len(state["missing"]) == 2 and all(
        x["turns"] == [3] for x in state["missing"]
    )
    assert state["decision"] == "decision_required" and not review_stub.calls


def test_adaptive_offer(tmp_path, monkeypatch):
    if not os.getenv("ACADEMY_DEV96_FIXTURE_PACK"):
        pytest.skip("local execution manifests")
    from contextlib import nullcontext
    from venom_module_academy.training.scripts.academy import vast_quote as q

    original = Path(os.environ["ACADEMY_DEV96_FIXTURE_PACK"])
    directory, root = source(tmp_path)
    for name in (
        *job.INPUTS,
        "control.zip",
        "candidate.zip",
        "request.json",
        "campaign.json",
    ):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original / name, root / name)
    shutil.copytree(original / "staging", root / "staging")
    write(
        root / "request.json",
        dict(job.read(root / "request.json"), campaign_id=root.name),
    )
    campaign = dict(
        job.read(root / "campaign.json"),
        id=root.name,
        vast=job.read(original / "prelaunch-53.json")["proposed_vast"],
    )
    write(root / "campaign.json", campaign)
    populate(root)
    frozen = job.sha(root / "campaign.json")
    quote = SimpleNamespace(
        hourly_usd=Decimal("0.724445"),
        transfer_usd=Decimal("0.164387"),
        total_usd=Decimal("0.804313"),
        observed_at=datetime.now(timezone.utc),
    )
    row = SimpleNamespace(offer=dict(id=8, inet_down=591), quote=quote)
    env = SimpleNamespace(
        client=SimpleNamespace(account=lambda: dict(credit=1)),
        search=lambda profile: [row],
    )
    monkeypatch.setattr(
        q.VastTextRental,
        "from_settings",
        lambda: SimpleNamespace(_service=lambda: nullcontext(env)),
    )
    monkeypatch.setattr(q, "verify_template", lambda *_: None)
    monkeypatch.setattr(q, "eligible_offers", lambda rows, profile: rows)
    with pytest.raises(ValueError, match="no_vast_offer_within_budget"):
        job._refresh(root, directory, job.read(root / "campaign.json"))
    row.offer["inet_down"] = 1800
    monkeypatch.setattr(
        job.controller.reviews, "provider_limits", lambda plan: dict(blockers=["daily"])
    )
    result = job.prepare(directory, refresh_vast=True)
    assert result["decision"] == "ready_for_approval", result["blockers"]
    assert result["start_blockers"] == ["provider_daily"]
    assert result["offer"]["market"]["minutes"] == 52
    assert result["economics"]["options"]["vast"]["lease_margin_seconds"] >= 61
    assert result["economics"]["total_microusd"] == 1042240
    assert not result["automatic_start"]
    assert job.prepare(directory, "resume")["plan_sha256"] == result["plan_sha256"]
    assert job.sha(root / "campaign.json") == frozen


def test_limit_and_worker_pause(tmp_path, review_stub, monkeypatch):
    directory, root = source(tmp_path)
    cache, archives = populate(root)
    break_one(cache, archives)
    monkeypatch.setattr(r.runtime.SETTINGS, "OPENROUTER_CONVERSATION_LIMIT_USD", 0)
    state = job.prepare(directory)
    assert "provider_conversation" in state["blockers"]
    assert "review_plan_sha256" not in state
    monkeypatch.setattr(r.runtime.SETTINGS, "OPENROUTER_CONVERSATION_LIMIT_USD", 1)
    grant = job.prepare(directory)["review_plan_sha256"]

    def pause(*args, **kwargs):
        raise job.Paused

    monkeypatch.setattr(r, "run", pause)
    assert job.prepare(directory, "resume", grant=grant)["stage"] == "paused"
    assert job.prepare(directory, "status")["stage"] == "paused"
    assert not review_stub.calls
