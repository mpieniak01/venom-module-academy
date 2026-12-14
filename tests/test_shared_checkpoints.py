"""Verify that Academy exposes the original training files in place."""

import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from venom_module_academy.services.remote_training.artifacts import (
    _files,
    record_checkpoint,
    result_file,
)
from venom_module_academy.services.remote_training.lifecycle import atomic_json
from venom_module_academy.services.training_experiments import remote_text_evidence
from venom_module_academy.services.training_experiments.adapters import resolve_adapter
from venom_module_academy.services.training_experiments.profiles import (
    digest,
    read_json,
)
from venom_module_academy.services.training_experiments.remote_text_qualification import (
    _publish_adapter,
)
from venom_module_academy.services.training_experiments.retention import (
    _referenced_runs,
)
from venom_module_academy.training.scripts.academy.omni_pl_chat_masks import (
    SNAPSHOT_PIN,
)

WEIGHTS = "adapter_model.safetensors"
CONFIG = "adapter_config.json"
RUN = "campaign-1"
RECIPE = {"rank": 4, "alpha": 8, "dropout": 0.0, "target_modules": ["q_proj"]}


def _checkpoint(root: Path) -> tuple[Path, dict]:
    pin = read_json(SNAPSHOT_PIN)
    checkpoint = root / "runs" / RUN / "training/checkpoint-2"
    checkpoint.mkdir(parents=True)
    atomic_json(
        checkpoint / CONFIG,
        {
            "base_model_name_or_path": pin["repo"],
            "r": RECIPE["rank"],
            "lora_alpha": RECIPE["alpha"],
            "lora_dropout": RECIPE["dropout"],
            "target_modules": r"model\.language_model\..*\.(q_proj)",
            "peft_type": "LORA",
            "task_type": "CAUSAL_LM",
            "bias": "none",
        },
    )
    (checkpoint / WEIGHTS).write_bytes(b"synthetic-checkpoint")
    return checkpoint, {
        "schema_version": 1,
        "adapter_id": "adapter-1",
        "label": "Synthetic adapter",
        "model": pin["repo"],
        "revision": pin["revision"],
        "snapshot_sha256": digest(SNAPSHOT_PIN),
        "config_sha256": digest(checkpoint / CONFIG),
        "weights_sha256": digest(checkpoint / WEIGHTS),
        "source": {"identity": RUN, "sha256": "a" * 64},
    }


def test_published_checkpoint_is_shared_and_protected(tmp_path, monkeypatch):
    common = tmp_path / "training"
    experiments = common / "experiments"
    registry = common / "previous-cycle" / "experiments"
    monkeypatch.setenv("OMNI_NATIVE_TEXT_ARTIFACT_ROOT", str(common))
    monkeypatch.setenv("OMNI_NATIVE_TEXT_CATALOG_ROOT", str(registry))
    checkpoint, adapter = _checkpoint(experiments)
    original_inode = (checkpoint / WEIGHTS).stat().st_ino

    _publish_adapter(experiments, checkpoint, adapter, RECIPE)
    record = registry / "adapters" / adapter["adapter_id"]
    assert {path.name for path in record.iterdir()} == {"adapter.json", "hashes.json"}
    metadata = read_json(record / "adapter.json")
    assert metadata["schema_version"] == 2
    assert metadata["artifact_path"] == checkpoint.relative_to(common).as_posix()
    assert resolve_adapter(experiments, adapter["adapter_id"], RECIPE) == (
        checkpoint,
        adapter,
    )
    assert _referenced_runs(experiments) == {RUN}
    assert _referenced_runs(registry) == set()
    _publish_adapter(experiments, checkpoint, adapter, RECIPE)
    assert (checkpoint / WEIGHTS).stat().st_ino == original_inode
    assert list(common.rglob(WEIGHTS)) == [checkpoint / WEIGHTS]

    (checkpoint / WEIGHTS).write_bytes(b"changed")
    with pytest.raises(ValueError, match="experiment_initial_adapter_changed"):
        resolve_adapter(experiments, adapter["adapter_id"], RECIPE)


def test_local_receipt_is_sealed_without_a_tar(tmp_path, monkeypatch):
    source = tmp_path / "runs" / RUN
    source.mkdir(parents=True)
    weights = source / WEIGHTS
    weights.write_bytes(b"synthetic")
    (source / "manifest.json").write_text(json.dumps({"run_id": RUN}))
    state = {
        "campaign_id": "series",
        "trials": [{"run_id": RUN, "status": "succeeded", "result_sha256": "a" * 64}],
    }
    source_files = {"manifest.json": source / "manifest.json", WEIGHTS: weights}

    def inventory(*_args, **_kwargs):
        return {
            "files": {
                name: {"size": path.stat().st_size, "sha256": digest(path)}
                for name, path in source_files.items()
            }
        }, source_files

    monkeypatch.setattr(remote_text_evidence, "_run_inventory", inventory)
    monkeypatch.setattr(remote_text_evidence, "_verify_inventory", lambda *_: None)
    monkeypatch.setattr(
        remote_text_evidence, "_receipt_body", lambda *_: {"run_id": RUN}
    )
    service = SimpleNamespace(
        experiments=SimpleNamespace(run_lock=lambda _: nullcontext())
    )
    evidence = tmp_path / "evidence"
    receipt = remote_text_evidence.seal_local_run(
        service, state, RUN, evidence, 10_000, timeout=None
    )
    assert receipt["archive_bytes"] == 0
    assert {p.name for p in (evidence / RUN).iterdir()} == {
        "verified.json",
        ".evidence.lock",
    }
    assert remote_text_evidence.read_run(evidence, RUN) == receipt
    weights.write_bytes(b"mutated")
    with pytest.raises(ValueError, match="remote_text_evidence_receipt_conflict"):
        remote_text_evidence.seal_local_run(
            service, state, RUN, evidence, 10_000, timeout=None
        )


def test_worker_result_maps_portable_names_to_one_checkpoint(tmp_path):
    result = tmp_path / "result"
    checkpoint = result / "stages" / "train-first" / "checkpoint"
    checkpoint.mkdir(parents=True)
    for name in (CONFIG, "receipt.json"):
        (checkpoint / name).write_text("{}")
    (checkpoint / WEIGHTS).write_bytes(b"synthetic")
    record_checkpoint(result, checkpoint)
    assert result_file(result, WEIGHTS) == checkpoint / WEIGHTS
    assert result_file(result, "checkpoint/receipt.json") == checkpoint / "receipt.json"
    assert _files(result, include_checkpoint=True) == {
        WEIGHTS: checkpoint / WEIGHTS,
        CONFIG: checkpoint / CONFIG,
        f"checkpoint/{WEIGHTS}": checkpoint / WEIGHTS,
        f"checkpoint/{CONFIG}": checkpoint / CONFIG,
        "checkpoint/receipt.json": checkpoint / "receipt.json",
    }
    assert list(result.rglob(WEIGHTS)) == [checkpoint / WEIGHTS]
