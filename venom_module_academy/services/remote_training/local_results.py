"""Read and publish manifests for training jobs on this computer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .artifacts import METADATA_MAX_BYTES
from .host import load_host
from .lifecycle import JobStore, atomic_json
from .paths import operator_path
from .remote_io import local_result


def _store(host_root: Path) -> JobStore:
    root = operator_path(host_root)
    if load_host(root).get("execution") != "local":
        raise ValueError("remote_training_local_result_requires_local_host")
    return JobStore(root)


def _read_manifest(path: Path) -> dict[str, Any]:
    path = operator_path(path)
    if not path.is_file() or path.stat().st_size > METADATA_MAX_BYTES:
        raise ValueError("remote_training_local_result_manifest_invalid")
    manifest = json.loads(path.read_text())
    if not isinstance(manifest, dict):
        raise ValueError("remote_training_local_result_manifest_invalid")
    return manifest


def collect_result(
    host_root: Path,
    run_id: str,
    destination: Path,
    include_checkpoint: bool,
    attempt: int | None,
) -> dict[str, Any]:
    _, manifest = local_result(_store(host_root), run_id, include_checkpoint, attempt)
    if destination.exists():
        if _read_manifest(destination) != manifest:
            raise ValueError("remote_collect_destination_exists")
    else:
        atomic_json(destination, manifest)
    return {"path": str(destination), "manifest": manifest}


def open_result(
    host_root: Path,
    path: Path,
    expected_run_id: str,
    expected_identity: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    """Rebuild the receipt from the pinned attempt under the trusted host root."""
    manifest = _read_manifest(path)
    attempt = manifest.get("attempt")
    if (
        manifest.get("kind") != "local-training-result"
        or manifest.get("run_id") != expected_run_id
        or type(attempt) is not int
        or attempt < 1
    ):
        raise ValueError("remote_training_local_result_manifest_invalid")
    result, observed = local_result(
        _store(host_root), expected_run_id, manifest.get("include_checkpoint"), attempt
    )
    if observed != manifest or manifest["receipt"]["identity"] != expected_identity:
        raise ValueError("remote_training_local_result_manifest_mismatch")
    return result, observed
