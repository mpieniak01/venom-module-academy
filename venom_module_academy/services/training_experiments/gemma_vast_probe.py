"""One sealed NF4 measurement using the same lease journal as the paired pilot."""

import os
import time
from pathlib import Path

from venom_module_academy.training.scripts.academy import (
    gemma_vast_baseline as baseline,
)

from .gemma_vast_executor import (
    VastExecutor,
    WorkloadProfile,
    _output,
    _require,
    _saved,
    file_lock,
    fingerprint,
    lease,
    operator_path,
    read_object,
    vast_quote,
    worker,
)
from .remote_text_vast import _CLEANUP_RESERVE_SECONDS


def _allocation(root, limits):
    prior = root / "prior-cost.json"
    reserved = read_object(prior)["reserved_microusd"] if prior.exists() else 0
    total = limits["vast_including_probe"]
    _require(type(reserved) is int and 0 <= reserved <= total - 3)
    return reserved, min(limits["lease"], (total - reserved) // 3)


def policy_for(root, digest, commit):
    _, request = baseline.prepare(root, digest)
    profile = WorkloadProfile.model_validate(read_object(root / "vast-profile.json"))
    limits = read_object(root / "campaign.json")["limits_microusd"]
    _require(root.name == request["run_id"] and len(root.name) <= 40)
    _require(
        profile.duration_minutes == 60
        and profile.vm_required
        and profile.mode == "inspect"
        and profile.template_configuration_sha256
        and profile.download_gb > 0
        and profile.upload_gb > 0
    )
    # Divide the remaining campaign budget between probe and both pilot arms.
    _, ceiling = _allocation(root, limits)
    profile = profile.model_copy(update={"duration_minutes": 38})
    # Reserve three leases even if the provider reports only provisional charges.
    return {
        "commit": commit,
        "profile": profile.model_dump(mode="json"),
        "seconds": profile.duration_minutes * 60,
        "max_hourly_microusd": limits["hourly"],
        "max_cost_microusd": ceiling,
    }


def check(executor, policy, digest):
    commit = policy["commit"]
    executor.guard("check", {"plan_sha256": digest, "commit": commit})
    _require(lease._checkout(commit)[1])
    lease._check_code(commit)
    path = "scripts/academy/gemma_vast_generate.py"
    _require(
        worker.pinned_source_checksum(commit, path)
        == worker.sha256(lease.MODULE_ROOT / lease._academy_path(path)),
        "baseline_evaluator_not_pinned",
    )
    vast_quote.ssh_profile(Path(os.environ["ACADEMY_GEMMA_SSH_CONFIG"]))


def _collect(executor, root, output, assignment, digest):
    cfg = {
        "program_arm": "probe",
        "academy_module": True,
        "commit": assignment["commit"],
        "seconds": 3600,
        "max_cost_microusd": assignment["limit"],
        "collection_reserve_seconds": 120,
    }
    while True:
        _require(
            executor.approved(assignment) and not (root / "stop.json").exists(),
            "baseline_stopped",
        )
        _require(
            executor.clock() + _CLEANUP_RESERVE_SECONDS < assignment["deadline_unix"],
            "baseline_deadline",
        )
        if (output / "ownership.json").exists():
            owner = read_object(output / "ownership.json")
            _require(
                owner["deadline_unix"] == assignment["deadline_unix"]
                and owner["binding"] == assignment["binding"]
                and owner["plan_sha256"] == assignment["lease_sha256"]
            )
            prepared = read_object(output / "config.json"), owner
        else:
            prepared = executor._qualify(output, assignment, cfg, probe_id=root.name)
        if prepared is not None:
            return baseline.measure(executor.rental, *prepared, root, digest)
        time.sleep(5)


def run(executor: VastExecutor, root, digest, commit):
    root = operator_path(root)
    intent = {
        "name": "probe",
        "plan_sha256": digest,
        "operation_id": fingerprint([root.name, digest, "probe"]),
    }
    output = _output(root, intent)
    output.mkdir(parents=True, mode=0o700, exist_ok=True)
    with file_lock(output / "probe.lock", blocking=False):
        receipt = None
        if not (output / "assignment.json").exists():
            policy = policy_for(root, digest, commit)
            _require(executor.approved(intent), "baseline_not_approved")
            check(executor, policy, digest)
            intent.update(
                deadline_at=executor.clock() + policy["seconds"] + 60,
                max_cost_microusd=policy["max_cost_microusd"],
            )
            try:
                receipt = executor._reserve(intent, root, policy, output, None)
            except Exception:
                if not (output / "assignment.json").exists():
                    raise
                # A lost create response may still correspond to a paid VM.
                worker._pin(
                    output / "abort.json", {"operation_id": intent["operation_id"]}
                )
        assignment = _saved(output, intent)
        receipt = receipt or executor.reconcile(intent, root)
        _require(receipt is not None, "baseline_reconciliation_pending")
        try:
            if not (output / "release-intent.json").exists():
                _require(
                    not (output / "abort.json").exists(), "baseline_create_uncertain"
                )
                policy = policy_for(root, digest, commit)
                _require(
                    assignment["commit"] == commit
                    and assignment["limit"] == policy["max_cost_microusd"]
                )
                _collect(executor, root, output, assignment, digest)
        finally:
            bill = executor.release(intent, receipt, root)
        return report(root, digest, assignment, bill)


def report(root, digest, assignment, bill):
    cases, request = baseline.prepare(root, digest)
    measurement = root / "measurement"
    result = read_object(measurement / "result.json")
    data = read_object(measurement / "generation-reply.json")["data"]
    _require(
        result
        == {
            **baseline.score(cases, data),
            "manifest_sha256": digest,
            "generation_sha256": worker.panel.fingerprint(data),
            "request_sha256": worker.panel.fingerprint(request),
        },
        "baseline_evidence_changed",
    )
    charged = bill.get("billed_microusd")
    limit = assignment["limit"]
    _require(worker._closed(root / "vast" / "probe"), "baseline_cleanup_pending")
    _require(
        type(charged) is int
        and 0 <= charged <= limit
        and bill["billing_status"] == "provisional",
        "baseline_cost_unresolved",
    )
    limits = read_object(root / "campaign.json")["limits_microusd"]
    reserved, ceiling = _allocation(root, limits)
    _require(limit == ceiling)
    limit += reserved
    return {
        **result,
        "billing": bill,
        "reserved_probe_microusd": limit,
        "pilot_arm_ceiling_microusd": min(
            limits["lease"], (limits["vast_including_probe"] - limit) // 2
        )
        if result["gap_confirmed"]
        else 0,
    }
