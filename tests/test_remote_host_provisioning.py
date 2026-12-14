import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from venom_module_academy.training.scripts.academy import (
    gemma_vast_lease,
    omni_remote_session,
)
from venom_module_academy.training.scripts.remote_training_host import prepare


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-C", str(root), *args],
        text=True,
    ).strip()


def pinned_checkout(root, sources):
    root.mkdir()
    git(root, "init", "-q")
    for name in sources:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"# {name}\n")
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Testing",
        "-c",
        "user.email=tests@example.invalid",
        "commit",
        "-qm",
        "Synthetic checkout",
    )
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def component(tmp_path, monkeypatch):
    academy = tmp_path / "academy with space"
    core = tmp_path / "core"
    entry = Path(prepare.__file__).resolve().relative_to(prepare.PACKAGE)
    academy_commit = pinned_checkout(
        academy,
        [
            entry,
            prepare.LOCK,
            prepare.CONTROL,
            prepare.LOCKS / "granite-operator-training-linux-py314.json",
            *(
                Path(name.replace(".", "/") + ".py")
                for name in prepare.RPC_MODULES.values()
            ),
        ],
    )
    core_commit = pinned_checkout(
        core,
        [
            "venom_core/__init__.py",
            "venom_core/config.py",
            "venom_core/services/runtime_admission.py",
        ],
    )
    monkeypatch.setattr(prepare, "PACKAGE", academy)
    monkeypatch.setattr(prepare, "__file__", str(academy / entry))
    return SimpleNamespace(
        code_root=academy,
        commit=academy_commit,
        core_root=core,
        core_commit=core_commit,
        python=Path("/usr/bin/python3"),
        uv=None,
        venv=tmp_path / "training-venv",
        snapshot=tmp_path / prepare.REVISION,
        root=tmp_path / "remote-training",
        admission_db=tmp_path / "admission.sqlite3",
        model_profile=None,
        functiongemma=False,
        apply=False,
    )


def test_plan_pins_both_repositories_and_writes_nothing(component):
    result = prepare.plan(component)
    assert result["commit"] == component.commit
    assert result["core_commit"] == component.core_commit
    assert not result["download_model"]
    assert not result["training_started"]
    assert not component.root.exists()
    assert not component.venv.exists()
    assert not component.snapshot.exists()


def test_source_and_sha_drift_rejected(component):
    component.core_commit = "f" * 40
    with pytest.raises(ValueError, match="host_commit_mismatch"):
        prepare.plan(component)


def test_missing_snapshot_and_existing_legacy_state_are_untouched(component):
    with pytest.raises(ValueError, match="host_snapshot_incomplete"):
        prepare.apply(component)
    assert not component.snapshot.exists()
    assert not component.root.exists()

    component.root.mkdir()
    legacy = component.root / "host.json"
    legacy.write_text('{"host_id":"original"}\n')
    with pytest.raises(ValueError, match="host_legacy_component_preserved"):
        prepare.apply(component)
    assert list(component.root.iterdir()) == [legacy]
    assert legacy.read_text() == '{"host_id":"original"}\n'
    assert not component.venv.exists()


def test_apply_uses_academy_locked_packages_and_existing_snapshot(
    component, monkeypatch
):
    component.snapshot.mkdir()
    for name in (
        "config.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "model.safetensors",
    ):
        (component.snapshot / name).write_bytes(b"synthetic fixture")
    metadata = {"config.json": "fixture", "tokenizer_config.json": "fixture"}
    (component.snapshot / prepare.MODEL_RECEIPT).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "model": prepare.MODEL,
                "revision": prepare.REVISION,
                "files": prepare.payload_hashes(component.snapshot),
                "native_snapshot_metadata": metadata,
            }
        )
    )
    before = {
        p.name: (p.stat().st_ino, p.read_bytes()) for p in component.snapshot.iterdir()
    }

    calls = []
    real_run = prepare.run

    def fake_run(command, **kwargs):
        if command[0] == "git":
            return real_run(command, **kwargs)
        calls.append(command)
        if "platform.python_version()" in command[-1]:
            return prepare.PYTHON
        if "venv" in command:
            component.venv.mkdir()
            (component.venv / "pyvenv.cfg").touch()
        if "host-init" in command:
            (component.root / "host.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "host_id": "test-host",
                        "execution": "remote",
                        "worker_python": str(component.venv / "bin/python"),
                        "snapshot": str(component.snapshot),
                        "admission_db": str(component.admission_db),
                        "code_root": str(component.core_root),
                    }
                )
            )
        return ""

    monkeypatch.setattr(prepare, "run", fake_run)
    monkeypatch.setattr(
        prepare.shutil, "disk_usage", lambda _: SimpleNamespace(free=20 * 1024**3)
    )
    monkeypatch.setattr(prepare, "native_metadata", lambda *_: metadata)
    component.apply = True
    assert prepare.apply(component)["prepared"]
    assert prepare.apply(component)["prepared"]
    assert sum("host-init" in call for call in calls) == 1
    assert any(
        "--require-hashes" in call and str(component.code_root / prepare.LOCK) in call
        for call in calls
    )
    assert any(
        prepare.CONTROL_MODULE + ".remote_env" in call
        and call[-1] == str(component.core_root)
        for call in calls
    )
    assert before == {
        p.name: (p.stat().st_ino, p.read_bytes()) for p in component.snapshot.iterdir()
    }
    assert os.access(component.root / "rpc-python", os.X_OK)
    receipt = json.loads((component.root / prepare.PROVISION_RECEIPT).read_text())
    assert receipt["commit"] == component.commit
    assert receipt["core_commit"] == component.core_commit


def test_wrapper_routes_legacy_wire_names_to_academy_with_exact_arguments(
    component, tmp_path
):
    runner = tmp_path / "python-probe"
    runner.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$PYTHONPATH" "$HF_HUB_OFFLINE" "$@"\n'
    )
    runner.chmod(0o700)
    wrapper = tmp_path / "rpc-python"
    wrapper.write_text(prepare.launcher_text(component, str(runner)))
    wrapper.chmod(0o700)
    expected_root = os.pathsep.join(
        map(str, (component.code_root, component.core_root))
    )
    for old, new in prepare.RPC_MODULES.items():
        result = subprocess.check_output(
            [wrapper, "-m", old, "--root", "/test/remote train", "status"], text=True
        ).splitlines()
        assert result == [
            expected_root,
            "1",
            "-m",
            new,
            "--root",
            "/test/remote train",
            "status",
        ]

    (component.core_root / "venom_core/config.py").write_text("modified\n")
    result = subprocess.run([wrapper, "-m", old], capture_output=True, check=False)
    assert result.returncode != 0
    assert not result.stdout


def test_gemma_review_checks_both_source_layouts_at_the_original_commit(
    tmp_path, monkeypatch
):
    legacy = "venom_core/services/gemma4_operator/training_worker.py"
    academy = tmp_path / "academy"
    core = tmp_path / "core"
    new_commit = pinned_checkout(
        academy, list(map(gemma_vast_lease._academy_path, gemma_vast_lease._CODE))
    )
    old_commit = pinned_checkout(core, list(gemma_vast_lease._CODE))
    monkeypatch.setattr(gemma_vast_lease, "CORE_ROOT", core)
    monkeypatch.setenv("VENOM_ACADEMY_WORKER_REPO", str(academy))
    for root, sha, path in (
        (academy, new_commit, gemma_vast_lease._academy_path(legacy)),
        (core, old_commit, legacy),
    ):
        gemma_vast_lease._check_code(sha)

        original = (root / path).read_bytes()
        (root / path).write_text("local edits are ignored")
        assert (
            gemma_vast_lease.pinned_source_checksum(sha, legacy)
            == sha256(original).hexdigest()
        )


def test_omni_session_checks_both_source_layouts(tmp_path):
    core = tmp_path / "core"
    academy = tmp_path / "academy"
    source = "scripts/llm/omni_native_snapshot.json"
    code = "scripts/academy/omni_pl_chat_p1.sh"
    for filename in (source, code):
        old = core / filename
        new = academy / omni_remote_session.ACADEMY_WORKER / filename
        old.parent.mkdir(parents=True, exist_ok=True)
        new.parent.mkdir(parents=True, exist_ok=True)
        assert omni_remote_session._worker_source(core, filename) == old
        assert omni_remote_session._worker_source(academy, filename) == new


@pytest.mark.parametrize("fail", [False, True])
def test_sandbox_qualification_checks_both_modes_and_cleans_up(
    tmp_path, monkeypatch, fail
):
    from venom_module_academy.training.scripts.remote_training_host import check_sandbox

    calls = []

    class Tool:
        def __init__(self, workspace, image, _, *, readonly):
            assert (workspace / "probe.txt").read_text() == "sandbox qualification\n"
            assert image.startswith("sha256:")
            self.readonly = readonly
            calls.append(readonly)

        def execute(self, command, timeout):
            assert "git --no-optional-locks status" in command
            assert timeout == 10
            return {
                "exit_code": int(fail and self.readonly),
                "stdout": "?? probe.txt\n",
                "workspace_error": None,
                "execution_timed_out": False,
                "execution_killed": False,
                "output_truncated": False,
            }

        def close(self):
            calls.append("close")

    monkeypatch.setattr(
        check_sandbox,
        "load_frozen",
        lambda _: ({"sandbox_image": "sha256:" + "a" * 64}, []),
    )
    monkeypatch.setattr(check_sandbox, "DockerTool", Tool)
    monkeypatch.setattr(
        check_sandbox, "cleanup_owned", lambda _: not calls.append("cleanup")
    )
    if fail:
        with pytest.raises(RuntimeError, match="sandbox_check_failed:readonly"):
            check_sandbox.check(tmp_path / "manifest.json")
    else:
        status = check_sandbox.check(tmp_path / "manifest.json")
        assert status["checks"] == {"writable": "PASS", "readonly": "PASS"}
        assert status["gpu_used"] is False
    assert calls == [False, "close", True, "close", "cleanup"]
