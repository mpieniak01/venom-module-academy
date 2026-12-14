"""Synthetic records for checkpoint review and campaign qualification tests."""

import hashlib
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest


def _evidence(conversations=96):
    panel, p13, candidate = {}, {}, {}
    for index in range(conversations):
        conversation = f"C{index:03}"
        group = "SKWR"[index % 4]
        turns = {f"T{turn}": ["helpful", "safe"] for turn in range(4)}
        panel[conversation] = {"group": group, "turns": turns}
        verdicts = {
            turn: {"criteria": {"helpful": True, "safe": True}, "critical": False}
            for turn in turns
        }
        p13[conversation] = verdicts
        candidate[conversation] = json.loads(json.dumps(verdicts))
    return panel, p13, candidate


@pytest.fixture
def checkpoint_review_campaign(tmp_path, monkeypatch):
    from venom_module_academy.services.training_experiments import (
        campaign as campaign_module,
    )
    from venom_module_academy.services.training_experiments.campaign import (
        CampaignService,
    )

    panel, p13, candidate = _evidence()
    from venom_module_academy.services.training_experiments.conversation_review import (
        payload_sha,
    )

    panel_hash = payload_sha(panel)
    config_bytes = b'{"r":8,"alpha":16}'
    checkpoint_sha = "a" * 64
    config_sha = hashlib.sha256(config_bytes).hexdigest()
    snapshot_sha = "b" * 64
    dataset_sha = "c" * 64
    protocol_sha = "d" * 64
    model = "LiquidAI/LFM3-Omni-2B"
    p13_identity = {
        "model": model,
        "weights_sha256": "e" * 64,
        "config_sha256": "f" * 64,
        "snapshot_sha256": snapshot_sha,
    }
    candidate_identity = {
        "model": model,
        "weights_sha256": checkpoint_sha,
        "config_sha256": config_sha,
        "snapshot_sha256": snapshot_sha,
    }
    run_id = "campaign-0a-01"
    campaign_id = "academy-0a"
    expected_identity = {
        "model": model,
        "base_sha256": snapshot_sha,
        "dataset_sha256": dataset_sha,
        "protocol_sha256": protocol_sha,
    }
    candidate_record = {
        "identity": expected_identity,
        "source": {"sha256": "1" * 64},
        "candidate_sha256": checkpoint_sha,
    }
    parent_record = {
        "split": "dev",
        "source": {"sha256": "2" * 64},
        "candidate_sha256": p13_identity["weights_sha256"],
        "candidate_config_sha256": p13_identity["config_sha256"],
        "identity": expected_identity,
    }
    report = {
        "summaries": {
            "base": {"total": {"n": 96, "usable": 50, "critical": 0}},
            "candidate": {"total": {"n": 96, "usable": 75, "critical": 0}},
        }
    }
    fake = SimpleNamespace(root=tmp_path)
    run_dir = tmp_path / "runs" / run_id
    config_path = run_dir / "training" / "checkpoint-13" / "adapter_config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_bytes(config_bytes)
    fake.run_dir = lambda _run: run_dir
    fake.run_lock = lambda _run: nullcontext()
    fake.checkpoint_report = lambda *_args: (
        report,
        candidate_record["source"]["sha256"],
    )
    monkeypatch.setattr(
        campaign_module.quality_native,
        "native_record",
        lambda *_args: candidate_record,
    )
    monkeypatch.setattr(
        campaign_module.quality_native,
        "get_record",
        lambda *_args: parent_record,
    )
    monkeypatch.setattr(
        campaign_module.quality_guard,
        "evaluate",
        lambda _policy, _record, protocol: (
            {
                "status": "passed",
                "parent_delta": {
                    "usable_delta": 0.25,
                    "critical_delta": 0.0,
                    "full_pass_delta": 0.25,
                },
            },
            protocol,
        ),
    )
    service = CampaignService(fake)
    service._verify_quality_policy = lambda _plan: None
    plan = {
        "campaign_id": campaign_id,
        "plan_sha256": "3" * 64,
        "profile_identity": "4" * 64,
        "checkpoint_evaluation_identity": expected_identity,
        "checkpoint_steps": [13],
        "selection": {
            "min_usable_delta": 0.05,
            "max_critical_delta": 0,
            "protect_parent_full_pass": False,
        },
        "quality_policy": {"parent_reference_record_id": "history:p13"},
        "budget": {"max_seconds": 600},
        "final_qualification": {
            "inputs_id": "final",
            "reserve_seconds": 30,
            "conversation_review_required": True,
            "conversation_review_id": "final-01",
        },
        "conversation_review": {
            "panel_sha256": panel_hash,
            "receipt_id_prefix": "review-0a",
        },
        "variants": [
            {
                "run_id": run_id,
                "initial_adapter": {
                    "model": p13_identity["model"],
                    "weights_sha256": p13_identity["weights_sha256"],
                    "config_sha256": p13_identity["config_sha256"],
                    "snapshot_sha256": p13_identity["snapshot_sha256"],
                },
            }
        ],
    }
    return (
        service,
        plan,
        run_id,
        panel,
        p13,
        candidate,
        p13_identity,
        candidate_identity,
    )
