"""Pin and collect holdout inputs from an existing local Academy campaign."""

from pathlib import Path

from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.services.remote_training.paths import operator_path

from venom_core.core.environment_policy import ensure_data_mutation_allowed

from .campaign import CampaignService
from .profiles import read_json
from .remote_text_evidence import (
    _RECEIPT,
    _run_directory,
    _sha,
    seal_local_run,
)
from .service import ExperimentService


def _directory(academy_root: Path, campaign: CampaignService, campaign_id: str) -> Path:
    name = campaign.directory(campaign_id).name
    return operator_path(academy_root / "local-text-qualification" / name)


def _plan_identity(state: dict) -> dict:
    plan = state["plan"]
    return {
        "source": "local",
        "campaign_id": state["campaign_id"],
        "plan_sha256": _sha(plan["plan_sha256"]),
        "profile_identity": _sha(plan["profile_identity"]),
    }


def pin_local(
    academy_root: Path,
    campaign_id: str,
    *,
    final_test_sha256: str,
    final_calibration_sha256: str,
) -> dict:
    """Bind both hashes before the local campaign starts, allowing identical retries."""
    ensure_data_mutation_allowed("academy_local_text_qualification_pin")
    campaign = CampaignService(ExperimentService(academy_root))
    with file_lock(campaign.directory(campaign_id) / ".state.lock"):
        state = campaign.status(campaign_id)
        return pin_state(
            academy_root,
            state,
            final_test_sha256=final_test_sha256,
            final_calibration_sha256=final_calibration_sha256,
        )


def pin_state(
    academy_root: Path,
    state: dict,
    *,
    final_test_sha256: str,
    final_calibration_sha256: str,
) -> dict:
    """Persist pre-start pins under the caller's campaign state lock."""
    campaign = CampaignService(ExperimentService(academy_root))
    directory = _directory(academy_root, campaign, state["campaign_id"])
    pins = {
        "final_test_sha256": _sha(final_test_sha256),
        "final_calibration_sha256": _sha(final_calibration_sha256),
    }
    expected = {**_plan_identity(state), "pins": pins}
    location = operator_path(directory / "holdout-pins.json")
    if location.exists():
        if read_json(location) != expected:
            raise ValueError("remote_text_final_local_pins_changed")
    elif state["status"] == "planned" and state["started_at"] is None:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_json(location, expected)
    else:
        raise ValueError("remote_text_final_local_pins_required_before_start")
    return expected


def _check_receipt_budget(
    campaign: CampaignService, state: dict, evidence: Path, run_id: str
) -> None:
    if not campaign._artifact_budget(state):
        raise ValueError("campaign_storage_budget_exhausted")
    directory = _run_directory(evidence, run_id)
    if (directory / _RECEIPT).exists():
        return
    budget = state["plan"]["budget"]
    available = min(
        budget["max_artifact_bytes"] - state["artifact_bytes"],
        campaign.experiments.free_storage_bytes(state["plan"]["profile_id"])
        - budget["min_free_bytes"],
    )
    if available < 64 * 1024:
        raise ValueError("campaign_storage_budget_exhausted")


def collect_local(
    academy_root: Path, campaign_id: str, *, timeout: int | None = None
) -> tuple[Path, dict, dict, dict[str, str]]:
    """Seal and verify exactly the finalist of a completed local CampaignService."""
    ensure_data_mutation_allowed("academy_local_text_qualification_collect")
    campaign = CampaignService(ExperimentService(academy_root))
    directory = _directory(academy_root, campaign, campaign_id)
    location = operator_path(directory / "holdout-pins.json")
    if not location.is_file():
        raise ValueError("remote_text_final_local_pins_required_before_start")
    record = read_json(location)
    state = campaign.status(campaign_id)
    if state.get("phase") in {"qualification", "complete"}:
        state = {**state, "status": state["training_status"]}
    if state["status"] not in {"succeeded", "timed_out", "stopped"}:
        raise ValueError("remote_text_final_campaign_not_finished")
    if {key: value for key, value in record.items() if key != "pins"} != _plan_identity(
        state
    ):
        raise ValueError("remote_text_final_local_pins_changed")
    pins = {
        name: _sha(record["pins"][name])
        for name in ("final_test_sha256", "final_calibration_sha256")
    }
    run_id = state.get("selected_run_id")
    if not isinstance(run_id, str):
        raise ValueError("remote_text_final_candidate_missing")
    evidence = directory / "evidence"
    max_bytes = state["plan"]["budget"]["max_artifact_bytes"]
    if state["plan"].get("final_qualification"):
        _check_receipt_budget(campaign, state, evidence, run_id)
    receipt = seal_local_run(
        campaign,
        state,
        run_id,
        evidence,
        max_bytes,
        timeout=timeout,
    )
    return evidence, state, {run_id: receipt}, pins
