from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

from venom_module_academy.api.routes import academy_conversion


@contextmanager
def _dummy_lock(_path: Path):
    yield


@pytest.mark.asyncio
async def test_academy_conversion_selection_and_dataset_ids(tmp_path: Path):
    workspace = {
        "base_dir": tmp_path,
        "metadata_file": tmp_path / "files.json",
        "source_dir": tmp_path / "source",
        "converted_dir": tmp_path / "converted",
    }
    items = [
        {"category": "converted", "selected_for_training": True, "file_id": "ok-id"},
        {"category": "converted", "selected_for_training": True, "file_id": "../bad"},
        {"category": "source", "selected_for_training": True, "file_id": "src"},
    ]

    selected = academy_conversion.get_selected_converted_file_ids(
        workspace=workspace,
        user_conversion_metadata_lock_fn=_dummy_lock,
        load_user_conversion_metadata_fn=lambda _path: items,
        check_path_traversal_fn=lambda fid: ".." not in fid,
    )
    assert selected == ["ok-id"]

    explicit = academy_conversion.resolve_conversion_file_ids_for_dataset(
        requested_ids=["a", "b"],
        selected_ids_fn=lambda: ["x"],
    )
    fallback = academy_conversion.resolve_conversion_file_ids_for_dataset(
        requested_ids=None,
        selected_ids_fn=lambda: ["x"],
    )
    assert explicit == ["a", "b"]
    assert fallback == ["x"]


def test_academy_conversion_list_files_payload_and_workspace_resolve(tmp_path: Path):
    workspace = {
        "base_dir": tmp_path,
        "metadata_file": tmp_path / "files.json",
        "source_dir": tmp_path / "source",
        "converted_dir": tmp_path / "converted",
    }
    workspace["source_dir"].mkdir(parents=True, exist_ok=True)
    workspace["converted_dir"].mkdir(parents=True, exist_ok=True)

    items = [
        {"file_id": "s1", "category": "source", "name": "source.json"},
        {"file_id": "c1", "category": "converted", "name": "converted.jsonl"},
    ]

    payload = academy_conversion.list_conversion_files_for_user(
        user_id="u1",
        workspace=workspace,
        user_conversion_metadata_lock_fn=_dummy_lock,
        load_user_conversion_metadata_fn=lambda _path: items,
        normalize_conversion_item_fn=lambda item: {"id": item["file_id"]},
    )
    assert payload["user_id"] == "u1"
    assert payload["source_files"] == [{"id": "s1"}]
    assert payload["converted_files"] == [{"id": "c1"}]

    # Converted lookup uses global output dir first, then falls back to legacy per-user dir.
    legacy_file = workspace["converted_dir"] / "legacy.jsonl"
    legacy_file.write_text("{}", encoding="utf-8")
    resolved = academy_conversion.resolve_workspace_file_path(
        workspace,
        file_id="legacy.jsonl",
        category="converted",
        get_conversion_output_dir_fn=lambda: tmp_path / "global-converted",
    )
    assert resolved == legacy_file


def test_academy_conversion_resolve_workspace_invalid_category(tmp_path: Path):
    workspace = {
        "base_dir": tmp_path,
        "metadata_file": tmp_path / "files.json",
        "source_dir": tmp_path / "source",
        "converted_dir": tmp_path / "converted",
    }

    with pytest.raises(ValueError, match="Invalid file category"):
        academy_conversion.resolve_workspace_file_path(
            workspace,
            file_id="x",
            category="other",
            get_conversion_output_dir_fn=lambda: tmp_path,
        )
