"""Resolve immutable, operator-installed Omni LoRA inputs by catalog ID."""

from __future__ import annotations

import os
from pathlib import Path

from venom_module_academy.services.remote_training.paths import operator_path
from venom_module_academy.training.scripts.academy.omni_pl_chat_adapter import (
    HANDOFF_FIELDS,
    verify_initial_adapter,
)

from venom_core.config import SETTINGS
from venom_core.services.omni_adapter_catalog import AdapterEntry as AdapterEntry
from venom_core.services.omni_adapter_catalog import AdapterSource as AdapterSource
from venom_core.services.omni_adapter_catalog import list_adapters as catalog_entries
from venom_core.services.omni_adapter_catalog import read_entry

_CHANGED = "experiment_initial_adapter_changed"
_INCOMPATIBLE = "experiment_initial_adapter_incompatible"


def catalog_roots(experiment_root: Path) -> tuple[Path, Path]:
    """Resolve the shared registry and the original checkpoint boundary."""
    experiment_root = operator_path(experiment_root)
    catalog_setting = os.environ.get("OMNI_NATIVE_TEXT_CATALOG_ROOT", "").strip()
    artifact_setting = os.environ.get("OMNI_NATIVE_TEXT_ARTIFACT_ROOT", "").strip()
    if not catalog_setting and not artifact_setting:
        return experiment_root, experiment_root
    default_experiments = operator_path(
        Path(SETTINGS.ACADEMY_TRAINING_DIR) / "experiments"
    )
    catalog = operator_path(catalog_setting or default_experiments)
    artifacts = operator_path(artifact_setting or catalog)
    if experiment_root in (
        default_experiments,
        catalog,
    ) or experiment_root.is_relative_to(artifacts):
        return catalog, artifacts
    return experiment_root, experiment_root


def list_adapters(root: Path) -> list[dict]:
    catalog, artifacts = catalog_roots(root)
    return catalog_entries(catalog, artifact_root=artifacts)


def read_adapter(root: Path, adapter_id: str) -> tuple[Path, dict]:
    catalog, artifacts = catalog_roots(root)
    return read_entry(catalog, adapter_id, artifact_root=artifacts)


def resolve_adapter(root: Path, adapter_id: str, recipe: dict) -> tuple[Path, dict]:
    directory, entry = read_adapter(root, adapter_id)
    try:
        verify_initial_adapter(directory, runner_identity(entry), recipe)
    except ValueError as exc:
        raise ValueError(_CHANGED if str(exc) == _CHANGED else _INCOMPATIBLE) from exc
    return directory, entry


def verify_adapter_entry(root: Path, expected: dict, recipe: dict) -> Path:
    directory, entry = resolve_adapter(root, expected["adapter_id"], recipe)
    if entry != expected:
        raise ValueError(_CHANGED)
    return directory


def runner_identity(entry: dict) -> dict:
    return {key: entry[key] for key in HANDOFF_FIELDS}
