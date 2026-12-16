"""Exercise selection and budget enforcement without a provider account."""

import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from venom_core.infrastructure.providers.vast.models import (
    CostQuote,
    WorkloadProfile,
    now,
)

from venom_module_academy.training.scripts.academy import vast_quote


def offer(identifier, hourly, total, *, share="1", status="eligible", down=None):
    return SimpleNamespace(
        status=status,
        offer={
            "id": identifier,
            "cpu_ram": "64000",
            "gpu_frac": share,
            "compute_cap": 890,
            "inet_down": down,
        },
        quote=CostQuote(
            hourly_usd=Decimal(hourly),
            storage_hourly_usd=Decimal("0"),
            transfer_usd=Decimal("0"),
            total_usd=Decimal(total),
            samples_minutes_usd={},
            rates={},
            unknown=[],
        ),
    )


@pytest.fixture
def planner(tmp_path, monkeypatch):
    profile = WorkloadProfile(
        name="Gemma",
        cpu_arch="amd64",
        image="example/kvm@sha256:" + "a" * 64,
        vm_required=True,
        min_cpu_ram_mb=48000,
        upload_gb=5,
    )
    ssh = {
        "identity_file": str(tmp_path / "key"),
        "known_hosts": str(tmp_path / "known"),
    }
    monkeypatch.setattr(vast_quote, "ssh_profile", lambda _: ssh)
    env = Mock()
    env.client.account.return_value = {"credit": "0.61"}
    env.search.return_value = [
        offer(4, "0.36", "0.48", share="0.5"),
        offer(5, "0.51", "0.55"),
        offer(6, "0.38", "0.62"),
        offer(9, "0.39", "0.61"),
        offer(7, "0.4", "0.60"),
    ]

    def plan(profile, offer_id, *args, check_offer):
        chosen = next(
            row for row in env.search.return_value if row.offer["id"] == offer_id
        )
        check_offer(chosen)
        env.journal.plan.return_value = SimpleNamespace(
            plan_id="planned",
            checksum="sealed",
            expires_at=now() + timedelta(minutes=10),
            assessment=chosen,
            ssh_identity_file=ssh["identity_file"],
            ssh_known_hosts=ssh["known_hosts"],
        )
        return env.journal.plan.return_value

    env.plan.side_effect = plan
    return env, profile


def test_training_time_includes_all_resumes(tmp_path, monkeypatch):
    from venom_module_academy.services.remote_training import worker

    monkeypatch.setattr(worker, "_training_updates", lambda *_: 150)
    proof = tmp_path / "source.json"
    proof.write_text("{}")
    stage = Mock(side_effect=[{"training_seconds": v} for v in (2, 18, 1)])
    final, _, _ = worker._run_training_stages({}, tmp_path, tmp_path, {}, proof, stage)
    assert final["training_segments_seconds"] == [2, 18, 1]


def test_history_changes_only_eligible_offer_order(planner, tmp_path):
    from zipfile import ZipFile
    from venom_module_academy.services.training_experiments import (
        gemma_accounting as accounting,
    )

    def save(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    root = tmp_path / "past"
    plan = dict(
        pair_sha256="pair",
        code_sha256="code",
        generation_profile_sha256="profile",
        vast={"probe_sha256": "probe"},
        lease_forecast=dict(seconds=55, model_seconds=30, microusd=100),
    )
    save(root / "vast/control/assignment.json", dict(host_id=1, machine_id=2))
    for index, stage in enumerate(
        ("nf4", "control.train", "control.dev", "candidate.train", "candidate.dev")
    ):
        folder = (
            root / "measurement" if not index else root / "vast" / stage.split(".")[0]
        )
        folder.mkdir(parents=True, exist_ok=True)
        for offset, state in ((0, "running"), (10, "completed")):
            save(
                root / f"supervision/{index}-{offset:03}.json",
                dict(
                    invocation=index,
                    stage=stage,
                    state=state,
                    at=100 + 10 * index + offset,
                ),
            )
        if stage.endswith(".train"):
            archive = folder / "train.zip"
            with ZipFile(archive, "w") as bundle:
                bundle.writestr(
                    "payload/metrics.json",
                    json.dumps({"training_segments_seconds": [1, 2]}),
                )
            save(
                folder / "train-verified.json",
                dict(
                    archive=accounting.file_fingerprint(archive),
                    result={"complete": True},
                ),
            )
        else:
            data = dict(generation_seconds=3)
            save(folder / "generation-intent.json", dict(request_sha256="request"))
            save(
                folder / "generation-reply.json",
                dict(
                    data=data,
                    sha256=accounting.panel.fingerprint(data),
                    complete=True,
                    request_sha256="request",
                ),
            )
    charges = dict(
        lease_start=100,
        lease_end=160,
        billing_status="provisional",
        billed_microusd=101,
    )
    row = accounting.summarize(root, plan, charges)
    probe = accounting.summarize(root, plan, charges, probe_only=True)
    assert probe["model_seconds"] == 3 and not probe["eligible_for_history"]
    assert "delta_seconds" not in probe
    assert row["model_share"] == 0.25 and not row["majority"]
    assert row["overhead_seconds"] == 45
    assert row["model_allocated_microusd"] == 25
    assert row["overhead_allocated_microusd"] == 76
    assert not accounting.summarize(root, plan, {})["eligible_for_history"]
    assert row["delta_microusd"] == 1 and row["delta_seconds"] == 5
    assert sum(row["allocated_microusd"].values()) == 101
    assert row["stage_seconds"]["unattributed"] == 10
    save(root / "report.json", dict(plan=plan, lease_accounting=row))
    save(
        root / "state.json",
        dict(
            status="completed",
            report_sha256=accounting.file_fingerprint(root / "report.json"),
        ),
    )
    current = tmp_path / "next"
    save(current / "state.json", dict(plan=plan))
    history = accounting.history(current)
    assert history[(1, 2)]["penalty"] == 2
    env, profile = planner
    env.search.return_value[-1].offer.update(host_id=1, machine_id=2)
    receipt = vast_quote.save_plan(
        env,
        profile,
        tmp_path / "plan.json",
        "next",
        Decimal("0.5"),
        Decimal("0.8"),
        tmp_path / "profile.json",
        history=history,
    )
    assert receipt["offer"] == 9
    assert receipt["history_ranking"][-1]["offer"] == 7
    save(current / "state.json", dict(plan={**plan, "pair_sha256": "other"}))
    assert not accounting.history(current)
    save(current / "state.json", dict(plan=plan))
    save(root / "report.json", {})
    assert not accounting.history(current)
    for index in (0, 2, 4):
        folder = (
            root / "measurement"
            if not index
            else root / "vast" / ("control" if index == 2 else "candidate")
        )
        data = {"generation_seconds": 9}
        save(
            folder / "generation-reply.json",
            dict(
                data=data,
                sha256=accounting.panel.fingerprint(data),
                complete=True,
                request_sha256="request",
            ),
        )
    good = accounting.summarize(root, plan, charges)
    assert good["majority"] and good["model_seconds"] == 33
    pending = accounting.summarize(root, plan, {**charges, "billing_status": "partial"})
    assert not pending["eligible_for_history"] and "allocated_microusd" not in pending
    save(
        root / "supervision/restart-001.json",
        dict(invocation=6, stage="candidate.dev", state="running", at=140),
    )
    save(
        root / "supervision/restart-002.json",
        dict(invocation=6, stage="candidate.dev", state="completed", at=150),
    )
    overlap = accounting.summarize(root, plan, charges)
    assert "overlap" in overlap["issues"] and not overlap["eligible_for_history"]
    assert sum(overlap["stage_seconds"].values()) == 60
    (root / "supervision/restart-002.json").unlink()
    (root / "measurement/generation-reply.json").unlink()
    missing = accounting.summarize(root, plan, charges)
    assert (
        "missing_end" in missing["issues"]
        and "missing_or_invalid:nf4" in missing["issues"]
    )
    assert "model_share" not in missing


def test_select_plan_once_without_renting(planner, tmp_path):
    env, profile = planner
    args = (
        env,
        profile,
        tmp_path / "plan.json",
        "gemma",
        Decimal("0.5"),
        Decimal("0.8"),
        tmp_path / "profile.json",
    )
    receipt = vast_quote.save_plan(*args)
    assert receipt["offer"] == 7
    assert receipt["binding"]["profile"]["min_compute_cap"] == 800
    assert env.plan.call_args.args[0].min_compute_cap == 800
    assert "min_compute_cap" not in profile.model_dump(mode="json")
    assert receipt["rented"] is False
    assert env.plan.call_args.args[1] == 7
    assert env.plan.call_args.args[-1] == "destroy"
    assert env.plan.call_args.args[3] == Decimal("0.61")
    assert vast_quote.save_plan(*args) == receipt
    assert env.plan.call_count == 1
    assert env.search.call_count == 1
    env.create.assert_not_called()


@pytest.mark.parametrize(
    ("fast_rate", "hourly_limit", "expected_offer", "seconds", "estimate"),
    [
        ("0.45", "0.61", 2, 192, "0.354000"),
        ("0.55", "0.61", 1, 960, "0.400000"),
        ("0.45", "0.44", 1, 960, "0.400000"),
    ],
)
def test_campaign_prices_download_time_within_budget(
    planner, tmp_path, fast_rate, hourly_limit, expected_offer, seconds, estimate
):
    env, profile = planner
    profile = profile.model_copy(
        update={"duration_minutes": 60, "min_download_mbps": 200}
    )
    env.search.return_value = [
        offer(1, "0.4", "0.4", down=200),
        offer(2, fast_rate, fast_rate, down=1000),
    ]

    receipt = vast_quote.save_plan(
        env,
        profile,
        tmp_path / "plan.json",
        "gemma",
        Decimal(hourly_limit),
        Decimal("0.61"),
        tmp_path / "profile.json",
        weights_bytes=24_000_000_000,
    )

    assert receipt["offer"] == expected_offer
    assert receipt["transfer_ranking"]["download_seconds_estimate"] == seconds
    assert receipt["transfer_ranking"]["campaign_usd_estimate"] == estimate
    env.create.assert_not_called()


def test_exhausted_credit_prevents_plan(planner, tmp_path):
    env, profile = planner
    env.client.account.return_value = {"credit": "0.20"}
    output = tmp_path / "plan.json"
    with pytest.raises(ValueError, match="no_vast_offer_within_budget"):
        vast_quote.save_plan(
            env,
            profile,
            output,
            "gemma",
            Decimal("0.5"),
            Decimal("0.8"),
            tmp_path / "profile.json",
        )
    env.plan.assert_not_called()
    env.create.assert_not_called()
    assert not output.exists()


def test_campaign_reuses_plan_receipt_with_matching_scope(planner, tmp_path):
    from venom_module_academy.training.scripts.academy.gemma_vast_campaign import (
        _plan_from_receipt,
    )

    env, profile = planner
    receipt_path = tmp_path / "plan.json"
    receipt = vast_quote.save_plan(
        env,
        profile,
        receipt_path,
        "gemma",
        Decimal("0.5"),
        Decimal("0.8"),
        tmp_path / "profile.json",
    )
    job = {
        "campaign_id": "gemma",
        "max_cost_microusd": 800000,
        "plan_receipt": str(receipt_path),
    }
    assert _plan_from_receipt(job) == receipt
    for changes in (
        {"campaign_id": "other"},
        {"max_cost_microusd": 800001},
        {"plan_id": "other"},
    ):
        with pytest.raises(ValueError, match="rental_plan_receipt_mismatch"):
            _plan_from_receipt({**job, **changes})


def test_quote_only_overwrites_previous_quote(planner, tmp_path, monkeypatch):
    env, profile = planner
    output = tmp_path / "report.json"
    report = Mock(side_effect=[{"offers": []}, {"offers": [{"offer": 9}]}])
    monkeypatch.setattr(vast_quote, "quote", report)
    for count in (0, 1):
        vast_quote.save_quote(profile, output)
        assert len(json.loads(output.read_text())["offers"]) == count
    output.unlink()
    receipt = vast_quote.save_plan(
        env, profile, output, "gemma", Decimal("0.5"), Decimal("0.8"), tmp_path / "cfg"
    )
    with pytest.raises(ValueError, match="vast_quote_output_not_report"):
        vast_quote.save_quote(profile, output)
    assert report.call_count == 2
    assert json.loads(output.read_text()) == receipt


def test_private_plan_output_fails_before_side_effects(planner, tmp_path):
    env, profile = planner
    output = tmp_path / "secrets" / "plan.json"
    with pytest.raises(ValueError, match="operator_path_sensitive"):
        vast_quote.save_plan(
            env,
            profile,
            output,
            "gemma",
            Decimal("0.5"),
            Decimal("0.8"),
            tmp_path / "cfg",
        )
    env.plan.assert_not_called()
    env.search.assert_not_called()
    assert not output.parent.exists()


def test_quote_allows_unknown_gpu_name(planner, monkeypatch):
    from contextlib import nullcontext

    env, profile = planner
    env.client.instances.return_value = []
    env.client.volumes.return_value = []
    rental = Mock()
    rental._service.return_value = nullcontext(env)
    monkeypatch.setattr(vast_quote.VastTextRental, "from_settings", lambda: rental)
    monkeypatch.setattr(vast_quote, "verify_template", Mock())
    offers = vast_quote.quote(profile)["offers"]
    assert offers
    assert all(row["gpu"] is None for row in offers)


def test_refreshed_offer_rejected_before_save(planner, tmp_path):
    env, profile = planner

    def changed(*args, check_offer):
        check_offer(offer(7, "0", "0.1"))
        env.journal.save_plan()

    env.plan.side_effect = changed
    with pytest.raises(ValueError, match="vast_offer_changed"):
        vast_quote.save_plan(
            env,
            profile,
            tmp_path / "plan.json",
            "gemma",
            Decimal("0.5"),
            Decimal("0.8"),
            tmp_path / "cfg",
        )
    env.journal.save_plan.assert_not_called()
