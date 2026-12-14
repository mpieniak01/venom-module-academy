"""Locate the Venom host and the independently packaged Academy worker code."""

import os
from pathlib import Path

import venom_core

CORE_ROOT = Path(venom_core.__file__).resolve().parents[1]
MODULE_ROOT = Path(__file__).resolve().parents[2]
WORKER_PAYLOAD = MODULE_ROOT / "venom_module_academy" / "training" / "worker_payload"
WORKER_SCRIPTS = WORKER_PAYLOAD / "scripts" / "academy"
TRAINING_LOCKS = MODULE_ROOT / "venom_module_academy" / "training" / "locks"
TRAINING_PROFILES = MODULE_ROOT / "venom_module_academy" / "training" / "profiles"


def worker_pythonpath(core_root: str | Path = CORE_ROOT) -> str:
    """Let a child find both packages even when discovery loaded the module from a clone."""
    return os.pathsep.join((str(MODULE_ROOT), str(core_root)))
