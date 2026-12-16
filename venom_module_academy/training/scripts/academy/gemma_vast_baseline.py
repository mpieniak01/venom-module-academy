"""Measure an exact-copy editing task on a qualified remote NF4 host before training."""

from pathlib import Path
from venom_module_academy.training.scripts.academy import gemma_competence as competence
from venom_module_academy.training.scripts.academy import gemma_dev96 as dev96
from unicodedata import normalize

from venom_module_academy.services.remote_training.client import validate_run_id
from venom_module_academy.training.scripts.academy import gemma_vast_campaign as worker
from venom_module_academy.training.scripts.academy import (
    gemma_conversation_compare as panel,
)
from venom_module_academy.training.scripts.academy.gemma_vast_generate import (
    _matches_panel,
)


def prepare(root: Path, manifest_sha256: str):
    manifest = panel.read(root / "campaign.json")
    if (
        panel.fingerprint(manifest) != manifest_sha256
        or manifest["program"] != "nf4_edit_probe_v1"
    ):
        raise ValueError("baseline_manifest_changed")
    cases, digest = panel.read_panel(root / "dev.json")
    weights = panel.read(root / "weights.json")
    if (
        digest != manifest["dev_sha256"]
        or worker.sha256(root / "vast-profile.json") != manifest["profile_sha256"]
        or manifest["decision"]
        not in (
            "two_distinct_failed_finals_no_cutoff",
            "competence_v1",
            dev96.PROBE_DECISION,
        )
        or manifest["automatic_start"] is not False
        or manifest["baseline_training_gate_met"] is not False
        or manifest["limits_microusd"]
        != {
            "hourly": 800000,
            "lease": 1000000,
            "vast_including_probe": 2000000,
            "reviews": 50000,
            "per_review": 25000,
        }
        or not 0 < manifest["max_new_tokens"] < manifest["context"] <= 1024
        or worker.sha256(root / "weights.json") != manifest["weights_sha256"]
        or weights["model"] != worker.MODEL
        or weights["revision"] != worker.REVISION
        or not set(panel._WEIGHTS) <= weights["files"].keys()
        or len(cases) != 8
        or len({c["family_id"] for c in cases}) != 8
        or len({tuple(c["turns"]) for c in cases}) != 8
        or any(
            len(c["turns"]) != 3
            or len(c["expected"]) != 3
            or not all(isinstance(s, str) and s.strip() for s in c["expected"])
            for c in cases
        )
    ):
        raise ValueError("baseline_inputs_invalid")
    if manifest["decision"] == dev96.PROBE_DECISION:
        if manifest["target"] != dev96.TARGET:
            raise ValueError("baseline_manifest_changed")
        dev96.validate(cases, probe=True)
    elif manifest["decision"] == "competence_v1":
        competence.validate(cases, manifest["target"])
    elif any("criteria" in case for case in cases):
        raise ValueError("baseline_manifest_changed")
    request = {
        "base_only": True,
        "run_id": validate_run_id(manifest["id"]),
        "questions": [c["turns"] for c in cases],
        "weights": weights,
        **{k: manifest[k] for k in ("system", "seed", "context", "max_new_tokens")},
    }
    worker._rpc_bytes({**request, "recover_only": False})
    return cases, request


def score(cases, data):
    if "candidate" in data or not _matches_panel(
        data["base"], [c["turns"] for c in cases]
    ):
        raise ValueError("baseline_incomplete")
    passed = [0] * 3
    failures = []
    for case, rows in zip(cases, data["base"], strict=True):
        for index, (row, expected) in enumerate(
            zip(rows, case["expected"], strict=True)
        ):
            if row["cutoff"]:
                raise ValueError("baseline_truncated")
            if normalize("NFC", row["answer"].strip()) == normalize("NFC", expected):
                passed[index] += 1
            elif index == 2:
                failures.append(case["family_id"])
    analysis = (
        competence.classify(cases, data["base"])
        if any("criteria" in case for case in cases)
        else None
    )
    return {
        "competence": analysis,
        "passed_per_turn": passed,
        "failed_final_families": failures,
        "gap_confirmed": bool(analysis["confirmed"])
        if analysis
        else len(set(failures)) >= 2,
        "training_authorized": False,
    }


def probe_confirms(result, target):
    analysis = result["competence"]
    if target == dev96.TARGET:
        return bool(competence.confirmed(analysis["evidence"]))
    return target in analysis["confirmed"]


def measure(rental, cfg, owner, root, manifest_sha256, *, run_root=None):
    cases, request = prepare(root, manifest_sha256)
    if (
        not cfg.get("prepared_host")
        or not cfg.get("academy_module")
        or cfg["max_cost_microusd"] > 1000000
        or owner["run_id"] != request["run_id"]
        or owner["job_sha256"] != panel.fingerprint(cfg)
    ):
        raise ValueError("baseline_assignment_changed")
    source_root = root
    root = run_root or root
    output = root / "measurement"
    output.mkdir(mode=0o700, exist_ok=True)
    with worker.file_lock(output / "measure.lock", blocking=False):
        worker._pin(
            output / "binding.json",
            {"owner": owner, "manifest_sha256": manifest_sha256},
        )
        host = worker._owned_host(rental, cfg, owner)
        host.stop_path = root / "stop.json"
        data = worker._generation_reply(host, request, output)
        for key, path in (
            ("evaluator", "scripts/academy/gemma_vast_generate.py"),
            ("worker", "venom_core/services/gemma4_operator/training_worker.py"),
        ):
            if data[key] != worker.pinned_source_checksum(cfg["commit"], path):
                raise ValueError("generation_code_mismatch")
        result = {
            **score(cases, data),
            "manifest_sha256": manifest_sha256,
            "generation_sha256": panel.fingerprint(data),
            "request_sha256": panel.fingerprint(request),
        }
        if result["competence"]:
            manifest = panel.read(source_root / "campaign.json")
            if panel.fingerprint(manifest) != manifest_sha256:
                raise ValueError("baseline_manifest_changed")
            result["target"] = manifest["target"]
            result["gap_confirmed"] = probe_confirms(result, result["target"])
        worker._pin(output / "result.json", result)
        return result
