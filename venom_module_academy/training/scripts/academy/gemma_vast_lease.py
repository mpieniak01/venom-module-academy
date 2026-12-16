"""Adopt a pre-provisioned VM only after independent host and journal checks."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

from venom_core.infrastructure.providers.vast.client import ssh_fingerprint
from venom_core.services.vast_environments.ssh import ssh_args
from venom_module_academy.services.layout import CORE_ROOT, MODULE_ROOT
from venom_module_academy.services.training_experiments.remote_text_vast import (
    _host_values,
)

_PATHS = ("repo", "python", "root", "sandbox_manifest")
_CODE = (
    "scripts/academy/gemma_campaign_decision.py",
    "scripts/academy/gemma_conversation_compare.py",
    "scripts/academy/gemma_program.py",
    "scripts/academy/gemma_remote_review.py",
    "scripts/academy/gemma_review_qualification.py",
    "scripts/academy/gemma_vast_campaign.py",
    "scripts/academy/gemma_vast_generate.py",
    "scripts/academy/gemma_vast_lease.py",
    "scripts/remote_training_host/check_sandbox.py",
    "venom_core/services/remote_training/remote.py",
    "venom_core/services/gemma4_operator/training_worker.py",
)


def _git(root: Path, *args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, check=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError("controller_worker_not_pinned") from None


def _checkout(commit: str) -> tuple[Path, bool]:
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("controller_commit_mismatch")
    academy_root = Path(os.environ.get("VENOM_ACADEMY_WORKER_REPO", str(MODULE_ROOT)))
    for root, academy in ((academy_root.resolve(), True), (CORE_ROOT, False)):
        try:
            top = _git(root, "rev-parse", "--show-toplevel").strip().decode()
            if top != str(root):
                continue
            actual = _git(root, "rev-parse", "--verify", f"{commit}^{{commit}}")
        except ValueError:
            continue
        if actual.strip().decode() == commit:
            return root, academy
    raise ValueError("controller_commit_mismatch")


def _academy_path(path: str) -> str:
    if path.startswith("scripts/"):
        return "venom_module_academy/training/" + path
    return path.replace("venom_core/", "venom_module_academy/", 1)


def _source_checksum(root: Path, academy: bool, commit: str, path: str) -> str:
    if path not in _CODE:
        raise ValueError("controller_commit_mismatch")
    source = _academy_path(path) if academy else path
    return hashlib.sha256(
        _git(root, "cat-file", "blob", f"{commit}:{source}")
    ).hexdigest()


def pinned_source_checksum(commit: str, path: str) -> str:
    """Observe the reviewed remote source at the pinned release."""
    root, academy = _checkout(commit)
    return _source_checksum(root, academy, commit, path)


def _check_code(commit: str) -> None:
    root, academy = _checkout(commit)
    for path in _CODE:
        _source_checksum(root, academy, commit, path)


def _known_hosts_digest(path: Path) -> str:
    # SSH profiles can legitimately pin ~/.ssh/known_hosts, outside bundle roots.
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _check_trust(plan, record, known_hash):
    key = Path(plan.ssh_identity_file)
    known = Path(plan.ssh_known_hosts)
    if (
        not key.is_file()
        or key.is_symlink()
        or key.stat().st_mode & 0o077
        or not known.is_file()
        or known.is_symlink()
        or known.stat().st_mode & 0o022
        or not known.stat().st_size
        or _known_hosts_digest(known) != known_hash
        or ssh_fingerprint(Path(str(key) + ".pub").read_text()) != plan.ssh_fingerprint
    ):
        raise ValueError("prepared_host_key_mismatch")
    # OpenSSH can also match hashed known_hosts entries. Never learn a key
    # from the network and never log public-key lines from the local file.
    args = ssh_args(plan, record.instance)
    host = args[-1].split("@", 1)[1]
    port = args[args.index("-p") + 1]
    target = host if port == "22" else f"[{host}]:{port}"
    result = subprocess.run(
        ["ssh-keygen", "-F", target, "-f", str(known)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    if result.returncode:
        raise ValueError("prepared_host_key_missing")


def check_prepared(rental, cfg):
    """No provider access. Validate operator trust before any SSH command."""
    prepared = cfg["prepared_host"]
    if (
        not isinstance(prepared, dict)
        or set(prepared) != {*_PATHS, "known_hosts_sha256", "instance_id"}
        or type(prepared["instance_id"]) is not int
        or prepared["instance_id"] <= 0
        or not re.fullmatch(r"[a-f0-9]{64}", str(prepared["known_hosts_sha256"]))
    ):
        raise ValueError("invalid_prepared_host")
    host = _host_values(commit=cfg["commit"], **{k: prepared[k] for k in _PATHS})
    plan = rental._plan(cfg["plan_id"])
    if plan.finish_policy != "destroy" or plan.checksum != cfg.get("plan_sha256"):
        raise ValueError("dedicated_vm_required")
    record = rental.journal.record(cfg["plan_id"])
    rental._verify_running(plan, record)
    if record.instance_id != prepared["instance_id"]:
        raise ValueError("prepared_instance_changed")
    _check_code(cfg["commit"])
    _check_trust(plan, record, prepared["known_hosts_sha256"])
    return host


def qualify(rental, cfg, binding):
    host = check_prepared(rental, cfg)
    if "program_arm" in cfg and cfg.get("academy_module"):
        host["academy_module"] = True
    receipt = rental.qualify_prepared(**binding, **host)
    if (
        receipt["instance_id"] != cfg["prepared_host"]["instance_id"]
        or receipt["plan_sha256"] != cfg["plan_sha256"]
        or receipt["campaign_id"] != cfg["campaign_id"]
    ):
        raise ValueError("prepared_qualification_changed")
    return receipt
