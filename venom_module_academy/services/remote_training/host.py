"""Trusted host setup and portable Granite identities, without model loading."""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import socket
import subprocess
import uuid
from pathlib import Path

from venom_module_academy.services.gemma4_operator.profile import MODEL_LOADERS
from venom_module_academy.services.granite_operator.contract import (
    digest,
    file_digest,
    write_json,
)
from venom_module_academy.services.layout import CORE_ROOT, TRAINING_LOCKS
from venom_module_academy.services.model_worker_identity import (
    MODEL_SERVICES,
    portable_source_hash,
    portable_source_name,
)

_CHAT_TEMPLATE_FILENAME = "chat_template.jinja"
_TOKENIZER_CONFIG_FILENAME = "tokenizer_config.json"

FUNCTIONGEMMA_MODEL = "google/functiongemma-270m-it"


def is_functiongemma_model(model: object) -> bool:
    return model == FUNCTIONGEMMA_MODEL


GEMMA_MODELS = frozenset(MODEL_LOADERS)


def is_gemma_model(model: object) -> bool:
    return isinstance(model, str) and model in GEMMA_MODELS


PACKAGES = ("torch", "transformers", "peft", "bitsandbytes", "trl", "datasets")


def code_identity(code_root: Path, *, model: str | None = None) -> str:
    """Bind the executing model code or an explicitly addressed remote checkout."""
    local = code_root.resolve() == CORE_ROOT
    services = MODEL_SERVICES if local else code_root / "venom_core" / "services"
    families = ["granite_operator"]
    if is_gemma_model(model) or is_functiongemma_model(model):
        families.append("gemma4_operator")
    if is_functiongemma_model(model):
        families.append("functiongemma")
    sources = {}
    for family in families:
        package = services / family
        if not package.is_dir():
            raise ValueError(f"remote_training_model_code_missing:{family}")
        for path in sorted(package.glob("*.py")):
            name = portable_source_name(path) if len(families) > 1 else path.name
            sources[name] = portable_source_hash(path) if local else file_digest(path)
    return digest(sources)


def tokenizer_identity(snapshot: Path) -> tuple[str, str]:
    """Bind input rendering to native tokenizer files, not a model name alone."""
    names = (
        "tokenizer.json",
        _TOKENIZER_CONFIG_FILENAME,
        "special_tokens_map.json",
        _CHAT_TEMPLATE_FILENAME,
    )
    files = {
        name: file_digest(snapshot / name)
        for name in names
        if (snapshot / name).is_file()
    }
    if _TOKENIZER_CONFIG_FILENAME not in files:
        raise ValueError("remote_training_tokenizer_missing")
    config = json.loads((snapshot / _TOKENIZER_CONFIG_FILENAME).read_text())
    template = (
        (snapshot / _CHAT_TEMPLATE_FILENAME).read_text()
        if (snapshot / _CHAT_TEMPLATE_FILENAME).exists()
        else config.get("chat_template")
    )
    if not template:
        raise ValueError("remote_training_template_missing")
    return digest(files), digest(template)


def initialize(
    root: Path,
    *,
    worker_python: Path,
    snapshot: Path,
    admission_db: Path,
    code_root: Path,
    execution: str = "remote",
) -> dict:
    """Explicit operator configuration; cannot be changed by uploaded input."""
    if execution not in {"local", "remote"}:
        raise ValueError("remote_training_execution_invalid")
    if execution == "local":
        from .local_host import canonical_ledger

        if admission_db.absolute() != canonical_ledger(code_root):
            raise ValueError("remote_training_local_admission_ledger_mismatch")
    root = root.resolve()
    path = root / "host.json"
    if path.exists():
        raise ValueError("remote_training_host_already_initialized")
    if not worker_python.is_file() or not os.access(worker_python, os.X_OK):
        raise ValueError("remote_training_interpreter_missing")
    if not snapshot.is_dir() or not (code_root / "venom_core").is_dir():
        raise ValueError("remote_training_host_paths_missing")
    value = {
        "schema_version": 1,
        "execution": execution,
        "host_id": uuid.uuid4().hex,
        "worker_python": str(worker_python.absolute()),
        "snapshot": str(snapshot.resolve()),
        "admission_db": str(admission_db.absolute()),
        "code_root": str(code_root.resolve()),
    }
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(path, value)
    path.chmod(0o600)
    return {"configured": True, "host_id": value["host_id"], "gpu_qualified": False}


def load_host(root: Path) -> dict:
    path = root / "host.json"
    if path.is_symlink():
        raise ValueError("remote_training_host_symlink")
    host = json.loads(path.read_text())
    if host.get("schema_version") != 1 or not host.get("host_id"):
        raise ValueError("remote_training_host_invalid")
    return host


def binding(host: dict, identity: dict) -> str:
    """A proof cannot migrate to another host, boot, engine or dependency set."""
    return digest(
        {
            "host_id": host["host_id"],
            "host": socket.gethostname(),
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "portable": identity,
            "python": platform.python_version(),
            "gpu": subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=uuid,driver_version",
                    "--format=csv,noheader",
                ],
                text=True,
                timeout=10,
            ).strip(),
            "visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
            "coordinator": {
                p.name: file_digest(p)
                for p in sorted(Path(__file__).resolve().parent.glob("*.py"))
            },
            "versions": {name: importlib.metadata.version(name) for name in PACKAGES},
            "code": code_identity(Path(host["code_root"]), model=identity["model"]),
        }
    )


def dependencies_identity(code_root: Path, *, model: str | None = None) -> str:
    """Bind both the native model lock and minimal remote control closure."""
    if (
        model is not None
        and not is_gemma_model(model)
        and not is_functiongemma_model(model)
        and model != "ibm-granite/granite-4.2-3b"
    ):
        raise ValueError("remote_training_dependency_model_unsupported")
    training_lock = "granite-operator-training-linux-py314.txt"
    control_lock = "requirements-remote-training-control.txt"
    if code_root.resolve() == CORE_ROOT:
        training = TRAINING_LOCKS / training_lock
        control = TRAINING_LOCKS / control_lock
    else:
        training = code_root / "requirements" / "locks" / training_lock
        control = code_root / control_lock
    return digest({"training": file_digest(training), "control": file_digest(control)})
