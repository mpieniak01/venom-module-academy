"""Contract tests for the standalone model workers and retained receipts."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import textwrap

import pytest
from venom_module_academy.services.layout import CORE_ROOT, worker_pythonpath
from venom_module_academy.services.model_worker_identity import (
    MODEL_SERVICES,
    portable_source_hash,
)
from venom_module_academy.services.remote_training.host import (
    code_identity,
    dependencies_identity,
)
from venom_module_academy.training.scripts.academy import gemma_vast_lease


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        (
            "ibm-granite/granite-4.2-3b",
            "efb3cf3ce4c1db919634c4e8603069c0cee98dc0f079fb67548a484d094ce8fa",
        ),
        (
            "google/gemma-4-12B-it",
            "d0ef63ede892981b28b403fca17789e970c5093ea6bc499b684dd5fa2a8e8623",
        ),
        (
            "google/gemma-4-E4B-it",
            "d0ef63ede892981b28b403fca17789e970c5093ea6bc499b684dd5fa2a8e8623",
        ),
        (
            "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16",
            "d0ef63ede892981b28b403fca17789e970c5093ea6bc499b684dd5fa2a8e8623",
        ),
        (
            "google/functiongemma-270m-it",
            "9e4bb90713257abdc71e7c9bcdf2559197cd8a3194dcda9046decb34ebc96e1a",
        ),
    ],
)
def test_portable_bundle_identity_matches_legacy_release(model, expected):
    assert code_identity(CORE_ROOT, model=model) == expected
    assert dependencies_identity(CORE_ROOT, model=model) == (
        "3662ded7879d48b5289e2755978e1d8b1507b444e5d7dcfcf86f99371cab28a6"
    )


def test_edited_worker_gets_its_own_hash(tmp_path):
    source = MODEL_SERVICES / "granite_operator" / "cli.py"
    modified = tmp_path / source.parent.name / source.name
    modified.parent.mkdir()
    contents = source.read_bytes()
    modified.write_bytes(contents)
    assert portable_source_hash(modified) == portable_source_hash(source)
    assert portable_source_hash(modified) != hashlib.sha256(contents).hexdigest()

    changed = contents + b"\n# test subsequent edit\n"
    modified.write_bytes(changed)
    assert portable_source_hash(modified) == hashlib.sha256(changed).hexdigest()


def test_vast_proof_uses_the_pinned_remote_source(tmp_path, monkeypatch):
    legacy_path = "scripts/academy/gemma_vast_generate.py"
    source = tmp_path / legacy_path
    source.parent.mkdir(parents=True)
    source.write_bytes(b"remote evaluator\n")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, timeout=10)

    git("init", "--quiet")
    git("add", legacy_path)
    git(
        "-c",
        "user.email=academy-test@example.invalid",
        "-c",
        "user.name=Academy Test",
        "commit",
        "--quiet",
        "-m",
        "remote release",
    )
    commit = git("rev-parse", "HEAD").strip().decode()
    source.unlink()
    monkeypatch.setattr(gemma_vast_lease, "CORE_ROOT", tmp_path)
    monkeypatch.setattr(gemma_vast_lease, "_CODE", (legacy_path,))
    gemma_vast_lease._check_code(commit)
    assert gemma_vast_lease.pinned_source_checksum(commit, legacy_path) == (
        hashlib.sha256(b"remote evaluator\n").hexdigest()
    )


def test_imports_worker_backends_without_any_legacy_training_packages(tmp_path):
    code = textwrap.dedent(
        """
        import importlib
        import importlib.abc
        import sys

        class RejectLegacyTraining(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                names = (
                    "academy", "remote_training", "training_experiments",
                    "training_model_specs", "granite_operator", "gemma4_operator",
                    "functiongemma",
                )
                legacy = tuple(f"venom_core.services.{name}" for name in names)
                if fullname.startswith(legacy + ("venom_core.api.routes.academy",)):
                    raise RuntimeError(f"Imported legacy training: {fullname}")

        sys.meta_path.insert(0, RejectLegacyTraining())
        from venom_module_academy.api.router import router
        from venom_module_academy.services.model_worker_identity import MODEL_SERVICES
        from venom_module_academy.services.remote_training.worker import _model_backend
        from venom_module_academy.services.remote_training.verification import native_code_root
        from venom_module_academy.services.layout import CORE_ROOT

        assert router.routes and native_code_root() == CORE_ROOT
        for model in (
            "ibm-granite/granite-4.2-3b", "google/gemma-4-12B-it",
            "google/functiongemma-270m-it",
        ):
            name, _ = _model_backend(model)
            assert name.startswith("venom_module_academy.")
            importlib.import_module(name)

        for family in ("granite_operator", "gemma4_operator", "functiongemma"):
            for path in (MODEL_SERVICES / family).glob("*.py"):
                importlib.import_module(f"venom_module_academy.services.{family}.{path.stem}")
        """
    )
    call = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={"PYTHONPATH": worker_pythonpath()},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert call.returncode == 0, call.stderr
