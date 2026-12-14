from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from venom_module_academy.migration import (
    StateMigrationError,
    StatePaths,
    main,
    plan_state_migration,
)


def _write(root: Path, relative: str, data: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_cutover_keeps_state_ids_costs_and_artifacts_in_place(tmp_path):
    legacy = StatePaths.from_settings(tmp_path)
    adapter = tmp_path / "data/models/job_7/adapter"
    files = (
        _write(
            tmp_path,
            "data/training/jobs.jsonl",
            (json.dumps({"id": "job_7", "adapter_path": str(adapter)}) + "\n").encode(),
        ),
        _write(
            tmp_path, "data/training/uploads/metadata.jsonl", b'{"id":"dataset_3"}\n'
        ),
        _write(
            tmp_path,
            "data/training/user_data/owner/files.json",
            b'{"files":[{"id":"source_3"}]}',
        ),
        _write(
            tmp_path,
            "data/training/user_data/_converted_pool/source_3.jsonl",
            b'{"prompt":"Dzien dobry"}\n',
        ),
        _write(
            tmp_path,
            "data/training/experiments/runs/run_5/state.json",
            b'{"run_id":"run_5","status":"succeeded"}',
        ),
        _write(
            tmp_path,
            "data/training/experiments/campaigns/camp_9/state.json",
            b'{"id":"camp_9","run_id":"run_5","attempt":2,"cost_usd":"1.24","vm_released":true}',
        ),
        _write(
            tmp_path,
            "data/academy/self_learning/runs.jsonl",
            b'{"run_id":"learning_1","status":"completed"}\n',
        ),
        _write(
            tmp_path,
            "data/models/job_7/adapter/adapter_model.safetensors",
            b"synthetic adapter weights",
        ),
        _write(
            tmp_path,
            ".venom_runtime/vast/lease_2.json",
            b'{"id":"lease_2","campaign_id":"camp_9","cost_usd":"1.24","released":true}',
        ),
        _write(
            tmp_path,
            ".venom_runtime/openrouter/academy-review-reservations/charge_3.json",
            b'{"id":"charge_3","run_id":"run_5","status":"settled"}',
        ),
    )
    database = tmp_path / "data/training/experiments/runs.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("create table run_index (id text primary key, status text)")
        db.execute("insert into run_index values ('run_5', 'succeeded')")

    artifacts = (*files, database)
    original = {
        str(path): {
            "size": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in artifacts
    }

    module = StatePaths.from_settings(tmp_path)
    report = plan_state_migration(legacy, module, checksums=True)
    assert report["dry_run"] is True
    assert report["operations"] == []
    assert report["checksums"] == original
    assert plan_state_migration(module, checksums=True) == report

    jobs = [json.loads(line) for line in legacy.job_history.read_text().splitlines()]
    assert [(job["id"], Path(job["adapter_path"])) for job in jobs] == [
        ("job_7", adapter)
    ]
    campaign = json.loads(files[5].read_text())
    assert campaign == {
        "id": "camp_9",
        "run_id": "run_5",
        "attempt": 2,
        "cost_usd": "1.24",
        "vm_released": True,
    }
    lease = json.loads(files[8].read_text())
    assert lease["campaign_id"] == campaign["id"]
    assert lease["cost_usd"] == campaign["cost_usd"]
    assert lease["released"] == campaign["vm_released"]
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        assert db.execute("select id, status from run_index").fetchall() == [
            (campaign["run_id"], "succeeded"),
        ]
    assert {path for path in tmp_path.rglob("*") if path.is_file()} == set(artifacts)


def test_preview_is_default_and_creates_no_state(tmp_path, capsys):
    assert main(["--repo-root", str(tmp_path)]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report["checksums"] is None
    assert report["dry_run"] is True
    assert report["operations"] == []
    assert not any(path["present"] for path in report["paths"].values())
    assert list(tmp_path.iterdir()) == []


def test_namespaced_paths_preserve_legacy_jobs_and_self_learning_layout(tmp_path):
    paths = StatePaths.from_settings(tmp_path, {"ENVIRONMENT_ROLE": "preprod"})

    assert paths.training == tmp_path / "data/training/preprod"
    assert paths.user_data == paths.training / "user_data"
    assert paths.conversion_output == paths.user_data / "_converted_pool"
    assert paths.job_history == tmp_path / "data/training/jobs.jsonl"
    assert paths.self_learning == tmp_path / "preprod/data/academy/self_learning"
    assert paths.models == tmp_path / "data/models/preprod"
    assert paths.vast_journal == tmp_path / ".venom_runtime/preprod/vast"
    assert (
        paths.review_reservations
        == tmp_path / ".venom_runtime/preprod/openrouter/academy-review-reservations"
    )


def test_external_paths_stay_where_operator_configured_them(tmp_path):
    repo = tmp_path / "venom"
    repo.mkdir()
    existing = tmp_path / "saved-training"
    registry = existing / "host/registry"
    report_path = _write(registry, "result_7.json", b'{"run_id":"result_7"}')
    settings = {
        "ACADEMY_TRAINING_DIR": str(existing),
        "ACADEMY_USER_DATA_DIR": str(existing / "user_data"),
        "ACADEMY_MODELS_DIR": str(tmp_path / "shared-models"),
        "LOCAL_TRAINING_HOST_ROOT": str(existing / "host"),
        "RESULT_REGISTRY_ROOT": str(registry),
        "RESULT_QUARANTINE_ROOT": "data/import-quarantine",
    }

    paths = StatePaths.from_settings(repo, settings)
    report = plan_state_migration(paths, checksums=True)

    assert report["paths"]["training"]["target"] == str(existing)
    assert report["paths"]["job_history"]["target"] == str(
        repo / "data/training/jobs.jsonl"
    )
    assert report["paths"]["models"]["target"] == settings["ACADEMY_MODELS_DIR"]
    assert report["paths"]["result_registry"]["target"] == str(registry)
    assert list(report["checksums"]) == [str(report_path)]


def test_remap_fails_without_reading_or_overwriting_either_location(tmp_path):
    source = _write(tmp_path, "data/training/run.json", b"legacy")
    destination = _write(tmp_path, "new-training/run.json", b"other")
    legacy = StatePaths.from_settings(tmp_path)
    module = StatePaths.from_settings(
        tmp_path, {"ACADEMY_TRAINING_DIR": str(destination.parent)}
    )

    with pytest.raises(StateMigrationError, match="matching locations for training"):
        plan_state_migration(legacy, module, checksums=True)
    assert (source.read_bytes(), destination.read_bytes()) == (b"legacy", b"other")


@pytest.mark.parametrize("target", ["data/training", "data/training/output", "data"])
def test_shared_models_cannot_overlap_training_roots(tmp_path, target):
    with pytest.raises(
        StateMigrationError, match="state path (collision|is too broad)"
    ):
        paths = StatePaths.from_settings(tmp_path, {"ACADEMY_MODELS_DIR": target})
        plan_state_migration(paths)


@pytest.mark.parametrize(
    "target", ["../outside", "data/../outside", "", "/", "C:\\archive"]
)
def test_rejects_ambiguous_or_broad_paths(tmp_path, target):
    with pytest.raises(StateMigrationError, match="unsafe state path|too broad"):
        StatePaths.from_settings(tmp_path, {"ACADEMY_TRAINING_DIR": target})


def test_rejects_symlink_in_configured_root_ancestry(tmp_path):
    _write(tmp_path, "unrelated/user_data/run.json", b"outside state")
    (tmp_path / "data").symlink_to(tmp_path / "unrelated", target_is_directory=True)
    paths = StatePaths.from_settings(tmp_path)

    with pytest.raises(StateMigrationError, match="unsafe state path component"):
        plan_state_migration(paths)


def test_inventory_checks_existing_links_without_following_them(tmp_path):
    training = tmp_path / "data/training"
    training.mkdir(parents=True)
    outside = _write(tmp_path, "unrelated/weights", b"unrelated state")
    link = training / "external"
    link.symlink_to(outside.parent, target_is_directory=True)
    dangling = training / "dangling"
    dangling.symlink_to("nonexistent")

    paths = StatePaths.from_settings(tmp_path)
    assert plan_state_migration(paths)["checksums"] is None
    before = plan_state_migration(paths, checksums=True)
    assert before["operations"] == []
    assert before["checksums"][str(link)]["kind"] == "symlink"
    assert before["checksums"][str(dangling)] == {
        "kind": "symlink",
        "size": len("nonexistent"),
        "sha256": hashlib.sha256(b"nonexistent").hexdigest(),
    }
    assert len(before["checksums"]) == 2

    outside.write_bytes(b"changed external state")
    assert plan_state_migration(paths, checksums=True) == before
    dangling.unlink()
    dangling.symlink_to("also-missing")
    assert plan_state_migration(paths, checksums=True) != before


def test_checksum_rejects_special_file_without_opening_it(tmp_path):
    training = tmp_path / "data/training"
    training.mkdir(parents=True)
    os.mkfifo(training / "unexpected-pipe")

    with pytest.raises(StateMigrationError, match="unsafe state inventory entry"):
        plan_state_migration(StatePaths.from_settings(tmp_path), checksums=True)


def test_cli_reports_conflicting_module_override(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        main(
            [
                "--repo-root",
                str(tmp_path),
                "--module-setting",
                "ACADEMY_MODELS_DIR=data/relocated-models",
            ]
        )

    assert error.value.code == 2
    assert "matching locations for models" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_optional_judge_audits_use_their_existing_absolute_paths(tmp_path):
    audit = _write(tmp_path, "special-audit/judge-result.json", b'{"ok":true}')
    settings = {"VENOM_ACADEMY_JUDGE_V6_AUDIT_ROOT": str(audit.parent)}
    paths = StatePaths.from_settings(tmp_path, settings)
    report = plan_state_migration(paths, checksums=True)

    assert report["paths"]["judge_v6_audit"]["target"] == str(audit.parent)
    assert report["paths"]["judge_v5_audit"]["target"] is None
    assert list(report["checksums"]) == [str(audit)]


def test_rejects_non_dev_runtime_directory_overlapping_development(tmp_path):
    with pytest.raises(StateMigrationError, match="overlaps the development root"):
        StatePaths.from_settings(
            tmp_path,
            {
                "ENVIRONMENT_ROLE": "preprod",
                "VENOM_RUNTIME_STATE_ROOT": ".venom_runtime",
            },
        )


@pytest.mark.parametrize("catalog", ["shared/native-pl", "data/models/native-pl"])
def test_cutover_inventories_existing_and_new_catalog_entries(tmp_path, catalog):
    settings = {"OMNI_NATIVE_TEXT_CATALOG_ROOT": catalog}
    legacy = StatePaths.from_settings(tmp_path, settings)
    current_selection = _write(
        tmp_path, "data/training/active_adapter.json", b'{"active_version":"previous"}'
    )
    existing = _write(
        tmp_path, f"{catalog}/adapters/previous/adapter_model.safetensors", b"before"
    )
    before = plan_state_migration(legacy, checksums=True)

    published = _write(
        tmp_path, f"{catalog}/adapters/new/adapter_model.safetensors", b"after"
    )
    module = StatePaths.from_settings(tmp_path, settings)
    after = plan_state_migration(legacy, module, checksums=True)

    catalog_path = tmp_path / catalog / "adapters"
    assert after["paths"]["native_text_adapters"] == {
        "source": str(catalog_path),
        "target": str(catalog_path),
        "present": True,
    }
    assert after["operations"] == []
    assert set(after["checksums"]) == {
        str(current_selection),
        str(existing),
        str(published),
    }
    assert all(
        after["checksums"][path] == digest
        for path, digest in before["checksums"].items()
    )
    assert plan_state_migration(module, legacy, checksums=True) == after


def test_cutover_refuses_a_different_shared_catalog(tmp_path):
    before = StatePaths.from_settings(
        tmp_path, {"OMNI_NATIVE_TEXT_CATALOG_ROOT": "shared/current"}
    )
    after = StatePaths.from_settings(
        tmp_path, {"OMNI_NATIVE_TEXT_CATALOG_ROOT": "shared/other"}
    )
    with pytest.raises(
        StateMigrationError, match="matching locations for native_text_adapters"
    ):
        plan_state_migration(before, after)


def test_cutover_inventories_referenced_checkpoint_in_shared_state(tmp_path):
    settings = {
        "OMNI_NATIVE_TEXT_CATALOG_ROOT": "data/training/legacy/experiments",
        "OMNI_NATIVE_TEXT_ARTIFACT_ROOT": "data/training",
    }
    paths = StatePaths.from_settings(tmp_path, settings)
    current = _write(
        tmp_path,
        "data/training/experiments/runs/new/training/adapter_model.safetensors",
        b"new",
    )
    legacy = _write(
        tmp_path,
        "data/training/legacy/experiments/adapters/p13/adapter_model.safetensors",
        b"p13",
    )
    report = plan_state_migration(paths, checksums=True)
    assert report["operations"] == []
    assert set(report["checksums"]) == {str(current), str(legacy)}
