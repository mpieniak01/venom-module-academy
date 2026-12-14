"""Controller acceptance without a provider account or GPU."""

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from venom_module_academy.api.routes import academy_experiment_campaigns as routes
from venom_module_academy.services.remote_training.transport import TransportError
from venom_module_academy.services.training_experiments import remote_text
from venom_module_academy.services.training_experiments.remote_text import (
    RemoteTextService,
    RemoteTextSpec,
)

from venom_core.infrastructure.providers.vast.client import VastError

PLAN = "a" * 64
PROFILE = "b" * 64
RENTAL = "c" * 32
RUN = "campaign-night-01"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_text, "ensure_data_mutation_allowed", lambda _: None)
    local, rental, host = Mock(), Mock(), Mock()
    local.experiments.root = tmp_path
    local.validate.return_value = {"plan_sha256": PLAN, "profile_identity": PROFILE}
    rental.validate.return_value = {
        "cleanup_reserve_seconds": 180,
        "estimated_microusd": 500_000,
        "max_upload_bytes": 1000,
    }
    rental.cleanup.return_value = {"state": "destroyed"}
    rental.cost.return_value = {"estimated_microusd": 400_000}
    clock = Mock(return_value=1000.0)
    service = RemoteTextService(local, rental, lambda *_: host, clock=clock)
    spec = RemoteTextSpec.model_validate(
        {
            "environment_plan_id": RENTAL,
            "max_cost_microusd": 800_000,
            "campaign": {
                "campaign_id": "night",
                "profile_id": "pl_chat",
                "variants": [{}, {"rank": 8}],
                "review_mode": "automatic",
                "budget": {
                    "max_trials": 2,
                    "max_updates": 400,
                    "max_tokens": 500_000,
                    "max_seconds": 600,
                    "trial_seconds": 180,
                    "max_retries": 1,
                    "max_artifact_bytes": 1000,
                    "min_free_bytes": 0,
                },
            },
        }
    )
    host.plan.return_value = {"plan": {"plan_sha256": PLAN}, "status": "planned"}
    host.start.return_value = _remote("running")
    host.stop.return_value = _remote("stopped")
    return service, spec, clock, rental, host


def _remote(status, *, evaluated=False):
    return {
        "campaign_id": "night",
        "plan": {"plan_sha256": PLAN, "profile_identity": PROFILE},
        "cutoff_at": 1420.0,
        "status": status,
        "trials": [
            {"run_id": RUN, "status": "succeeded", "result_sha256": PROFILE}
            if evaluated
            else {"run_id": RUN, "status": "running"}
        ],
    }


def _launch(service, spec):
    planned = service.plan(spec)
    service.heartbeat()
    return service.start("night", planned["plan_sha256"])


def test_api_start_is_idempotent_and_controller_collects_then_cleans(
    setup, monkeypatch
):
    service, spec, _, rental, host = setup
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.require_experiment_access] = lambda: None
    monkeypatch.setattr(routes, "remote_text_service", lambda: service)
    client = TestClient(app)
    base = "/api/v1/academy/experiments/campaigns/remote/text"
    rental.validate.side_effect = VastError("vast.text_budget_exceeded")
    rejected = client.post(f"{base}/plan", json=spec.model_dump())
    assert rejected.status_code == 409
    assert rejected.json() == {
        "detail": {"code": "campaign_remote_cost_budget_exceeded"}
    }
    rental.validate.side_effect = None
    plan = client.post(f"{base}/plan", json=spec.model_dump())
    assert plan.status_code == 200
    rental.acquire.assert_not_called()
    start = {"plan_sha256": plan.json()["plan_sha256"]}
    assert client.post(f"{base}/night/start", json=start).status_code == 409
    service.heartbeat()
    queued = client.post(f"{base}/night/start", json=start).json()
    assert queued["status"] == "queued"
    assert queued["search_cutoff_at"] == 1420.0
    assert queued["deadline_at"] == 1600.0
    assert client.post(f"{base}/night/start", json=start).json() == queued
    assert client.get(base).json()["campaigns"] == [queued]
    assert service.tick("night")["status"] == "running"
    host.start.assert_called_once_with("night", PLAN, cutoff_at=1420.0)
    host.status.return_value = _remote("succeeded", evaluated=True)
    actions = []
    monkeypatch.setattr(
        remote_text,
        "sync_run",
        lambda *_args, **_kwargs: actions.append("synced") or {"archive_bytes": 20},
    )
    monkeypatch.setattr(
        remote_text,
        "summarize",
        lambda *_: {"outcome": "PROVISIONAL", "best_observed": {"run_id": RUN}},
    )
    rental.cleanup.side_effect = lambda *_args, **_kwargs: (
        actions.append("destroyed") or {"state": "destroyed"}
    )
    result = service.tick("night")
    assert actions == ["synced", "destroyed"]
    assert result["status"] == "completed"
    assert result["result"]["outcome"] == "PROVISIONAL"
    assert client.get(f"{base}/night").json() == result
    assert service.tick("night") == result
    rental.cleanup.assert_called_once()


def test_lost_start_reply_and_controller_restart_preserve_cutoff(setup):
    service, spec, clock, rental, host = setup
    _launch(service, spec)
    host.start.side_effect = TransportError("remote_ssh_timeout", retryable=True)
    assert service.tick("night")["status"] == "queued"
    clock.return_value = 1421.0
    host.status.return_value = _remote("running")
    rental.cleanup.return_value = {"state": "cleanup_pending"}
    restored = RemoteTextService(service.local, rental, service.host, clock=clock)
    result = restored.tick("night")
    assert result["search_cutoff_at"] == 1420.0
    assert result["status"] == "cleanup_pending"
    assert result["result"]["outcome"] == "INCONCLUSIVE"
    host.stop.assert_called_once_with("night")
    host.start.assert_called_once()
    rental.cleanup.return_value = {"state": "destroyed"}
    assert restored.tick("night")["status"] == "completed"


def test_no_ssh_response_after_deadline_does_not_hold_vm(setup):
    service, spec, clock, rental, host = setup
    _launch(service, spec)
    clock.return_value = 1600.0
    result = service.tick("night")
    assert result["status"] == "completed"
    assert result["result"]["outcome"] == "INCONCLUSIVE"
    host.start.assert_not_called()
    host.status.assert_not_called()
    rental.cleanup.assert_called_once_with(RENTAL, campaign_id="night")
