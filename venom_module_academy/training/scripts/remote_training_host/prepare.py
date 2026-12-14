"""Prepare a pinned Academy SSH training component; default is a read-only plan."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[4]
PACKAGE_DIR = Path("venom_module_academy")
LOCKS = PACKAGE_DIR / "training/locks"
HOST_MODULE = "venom_module_academy.training.scripts.remote_training_host"
CONTROL_MODULE = "venom_module_academy.services.remote_training"
PROVISION_RECEIPT = "academy-worker.json"

MODEL = "ibm-granite/granite-4.2-3b"
REVISION = "4e9c275e232f10211ec88644d106a1f6a1b60e06"
FUNCTIONGEMMA_MODEL = "google/functiongemma-270m-it"
FUNCTIONGEMMA_REVISION = "39eccb091651513a5dfb56892d3714c1b5b8276c"
PYTHON = "3.14.8"
MODEL_RECEIPT = "model-source.json"
METADATA = (
    "import json,sys; from pathlib import Path; "
    "from venom_module_academy.services.granite_operator.contract import snapshot_metadata; "
    "print(json.dumps(snapshot_metadata(Path(sys.argv[1]))))"
)
GEMMA_METADATA = (
    "import json,sys; from pathlib import Path; "
    "from venom_module_academy.services.gemma4_operator.profile import GemmaProfile; "
    "profile=GemmaProfile(**json.loads(sys.argv[2])); "
    "print(json.dumps(profile.validate_snapshot(Path(sys.argv[1]))))"
)
FUNCTIONGEMMA_METADATA = (
    "import hashlib,json,sys; from pathlib import Path; "
    "from transformers import AutoTokenizer; "
    "snapshot=Path(sys.argv[1]); tokenizer=AutoTokenizer.from_pretrained("
    "snapshot,local_files_only=True,trust_remote_code=False); "
    "print(json.dumps({'config.json':hashlib.sha256((snapshot/'config.json').read_bytes()).hexdigest(),"
    "'tokenizer_config.json':hashlib.sha256((snapshot/'tokenizer_config.json').read_bytes()).hexdigest(),"
    "'tokenizer_template_sha256':hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()}))"
)
LOCK = LOCKS / "granite-operator-training-linux-py314.txt"
CONTROL = LOCKS / "requirements-remote-training-control.txt"
RPC_MODULES = {
    "venom_core.services.remote_training.remote": CONTROL_MODULE + ".remote",
    "venom_core.services.training_experiments.remote_text_host": "venom_module_academy.services.training_experiments.remote_text_host",
    "scripts.remote_training_host.check_sandbox": HOST_MODULE + ".check_sandbox",
    "scripts.granite_operator.remote_inference": "venom_module_academy.training.scripts.granite_operator.remote_inference",
    "scripts.academy.gemma_vast_generate": "venom_module_academy.training.scripts.academy.gemma_vast_generate",
}


def data_path(value):
    path = Path(value).expanduser().absolute()
    if any(ord(c) < 32 for c in str(value)) or ".." in path.parts:
        raise ValueError("host_path_invalid")
    forbidden = {".ssh", ".aws", ".git", ".codex", "secrets", "credentials"}
    if any(p.lower() in forbidden or p.lower().startswith(".env") for p in path.parts):
        raise ValueError("host_path_sensitive")
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("host_path_symlink")
    roots = (
        Path.home(),
        Path.cwd(),
        Path("/workspace"),
        Path("/models"),
        Path("/mnt"),
        Path("/opt"),
        Path("/srv"),
        Path("/tmp"),
    )
    if not any(len(root.parts) > 1 and path.is_relative_to(root) for root in roots):
        raise ValueError("host_path_outside_roots")
    return path


def executable(value):
    path = Path(value).expanduser().absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("host_executable_missing")
    if any(ord(c) < 32 for c in str(path)):
        raise ValueError("host_executable_invalid")
    return path


def parser():
    value = argparse.ArgumentParser(description=__doc__)
    runtime = value.add_mutually_exclusive_group(required=True)
    runtime.add_argument("--python", type=executable, help="Existing Python 3.14.8")
    runtime.add_argument(
        "--uv",
        type=executable,
        help="Existing operator-installed uv; installs managed Python 3.14.8 on apply",
    )
    value.add_argument(
        "--code-root", type=data_path, default=PACKAGE, help="Academy checkout"
    )
    value.add_argument("--commit", required=True, help="Reviewed Academy commit")
    value.add_argument(
        "--core-root", type=data_path, required=True, help="Venom host checkout"
    )
    value.add_argument("--core-commit", required=True, help="Reviewed Venom commit")
    value.add_argument(
        "--venv", type=data_path, default=Path("/workspace/training-venv")
    )
    model = value.add_mutually_exclusive_group()
    model.add_argument(
        "--model-profile",
        type=data_path,
        help="Pinned Gemma profile from reviewed config; omitted keeps legacy Granite",
    )
    model.add_argument(
        "--functiongemma", action="store_true", help="Pinned FunctionGemma 270M"
    )
    value.add_argument(
        "--snapshot",
        type=data_path,
        help="Materialized model directory; defaults to /workspace/models/<revision>",
    )
    value.add_argument(
        "--root", type=data_path, default=Path("/workspace/data/remote-training")
    )
    value.add_argument(
        "--admission-db",
        type=data_path,
        default=Path("/workspace/data/runtime-admission.sqlite3"),
    )
    value.add_argument(
        "--apply",
        action="store_true",
        help="Install component using an existing verified snapshot",
    )
    return value


def model_profile(args):
    """Read the trusted repo's CPU-only identity module, without target packages."""
    path = getattr(args, "model_profile", None)
    if getattr(args, "functiongemma", False):
        return None
    if path is None:
        return None
    data_path(path)
    from venom_module_academy.services.gemma4_operator.profile import (
        PINNED_REVISIONS,
        GemmaProfile,
    )

    profile = GemmaProfile.load(path)
    if profile.revision != PINNED_REVISIONS[profile.model]:
        raise ValueError("host_model_revision_unpinned")
    return profile


def model_identity(args):
    if getattr(args, "functiongemma", False):
        return FUNCTIONGEMMA_MODEL, FUNCTIONGEMMA_REVISION
    profile = model_profile(args)
    return (profile.model, profile.revision) if profile else (MODEL, REVISION)


def check_checkout(root, commit, sources=()):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("host_commit_invalid")
    if run(["git", "rev-parse", "--show-toplevel"], cwd=root) != str(root):
        raise ValueError("host_checkout_root_mismatch")
    if run(["git", "rev-parse", "--verify", "HEAD"], cwd=root) != commit:
        raise ValueError("host_commit_mismatch")
    if run(["git", "status", "--porcelain"], cwd=root):
        raise ValueError("host_checkout_dirty")
    for name in sources:
        target = data_path(root / name)
        if not target.is_file():
            raise ValueError("host_source_missing")
    if sources:
        run(["git", "ls-files", "--error-unmatch", "--", *map(str, sources)], cwd=root)


def validate_sources(args):
    if args.code_root != PACKAGE:
        raise ValueError("host_academy_checkout_mismatch")
    sources = [
        Path(__file__).resolve().relative_to(PACKAGE),
        LOCK,
        CONTROL,
        PACKAGE_DIR / "training/locks/granite-operator-training-linux-py314.json",
        *(Path(module.replace(".", "/") + ".py") for module in RPC_MODULES.values()),
    ]
    if args.functiongemma:
        sources.extend(
            PACKAGE_DIR / "services/functiongemma" / name
            for name in ("encoding.py", "profile.py", "worker.py")
        )
    elif args.model_profile is not None:
        sources.extend(
            PACKAGE_DIR / "services/gemma4_operator" / name
            for name in ("profile.py", "training_worker.py")
        )
    check_checkout(args.code_root, args.commit, sources)
    check_checkout(
        args.core_root,
        args.core_commit,
        [
            "venom_core/__init__.py",
            "venom_core/config.py",
            "venom_core/services/runtime_admission.py",
        ],
    )


def validate(args):
    validate_sources(args)
    _, revision = model_identity(args)
    if args.snapshot is None:
        args.snapshot = Path("/workspace/models") / revision
    if args.snapshot.name != revision:
        raise ValueError("host_snapshot_revision_mismatch")
    paths = [args.code_root, args.core_root, args.venv, args.snapshot, args.root]
    for index, path in enumerate(paths):
        data_path(path)
        if any(
            path.is_relative_to(other) or other.is_relative_to(path)
            for other in paths[index + 1 :]
        ):
            raise ValueError("host_component_paths_overlap")
    admission = data_path(args.admission_db)
    if any(admission.is_relative_to(path) for path in paths):
        raise ValueError("host_component_paths_overlap")
    if args.python and not re.fullmatch(
        r"python(?:3(?:[.]14(?:[.]8)?)?)?", args.python.name
    ):
        raise ValueError("host_python_executable_invalid")
    if args.uv and args.uv.name != "uv":
        raise ValueError("host_uv_executable_invalid")


def plan(args):
    validate(args)
    python = str(args.venv / "bin/python")
    profile = model_profile(args)
    model, revision = model_identity(args)
    model_kind = (
        "functiongemma"
        if getattr(args, "functiongemma", False)
        else ("gemma" if profile else "granite")
    )
    return {
        "apply": args.apply,
        "code_root": str(args.code_root),
        "commit": args.commit,
        "core_root": str(args.core_root),
        "core_commit": args.core_commit,
        "python_version": PYTHON,
        "runtime": str(args.python or args.uv),
        "model_kind": model_kind,
        "install_managed_python": bool(args.uv),
        "venv": str(args.venv),
        "requirements": [str(LOCK), str(CONTROL)],
        "model": model,
        "revision": revision,
        "model_profile": profile.identity() if profile else None,
        "snapshot": str(args.snapshot),
        "download_model": False,
        "root": str(args.root),
        "remote_python": str(args.root / "rpc-python"),
        "worker_python": python,
        "gpu_qualified": False,
        "training_started": False,
    }


def run(command, *, cwd, env=None, timeout=600):
    process = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if process.returncode:
        # Provider/pip output can contain credentials. Only stable errors escape.
        raise RuntimeError("host_preparation_command_failed")
    return process.stdout.strip()


def environment(args):
    result = dict(os.environ)
    for name in ("PYTHONHOME", "PYTHONSTARTUP", "PYTHONPATH"):
        result.pop(name, None)
    result.update(
        PYTHONPATH=os.pathsep.join(map(str, (args.code_root, args.core_root))),
        ENV_FILE="/dev/null",
        PYTHONNOUSERSITE="1",
        PYTHONSAFEPATH="1",
        PYTHONDONTWRITEBYTECODE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
    )
    return result


def payload_hashes(snapshot):
    files = {}
    for path in sorted(snapshot.rglob("*")):
        relative = path.relative_to(snapshot)
        if relative.parts[0] == ".cache" or str(relative) == MODEL_RECEIPT:
            continue
        if path.is_symlink():
            raise ValueError("host_snapshot_payload_symlink")
        if path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            files[str(relative)] = digest.hexdigest()
    return files


def snapshot_weights(snapshot):
    weights = list(snapshot.glob("*.safetensors"))
    if not weights or any(
        p.is_symlink() or not p.is_file() or not p.stat().st_size for p in weights
    ):
        raise ValueError("host_snapshot_weights_missing")
    index = snapshot / "model.safetensors.index.json"
    if not index.is_file():
        return
    value = json.loads(index.read_text())
    shards = value.get("weight_map") if isinstance(value, dict) else None
    if not isinstance(shards, dict) or not shards:
        raise ValueError("host_snapshot_index_invalid")
    for name in shards.values():
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or not name.endswith(".safetensors")
            or not (snapshot / name).is_file()
        ):
            raise ValueError("host_snapshot_shard_missing")


def snapshot_provenance(snapshot, model, revision):
    receipt = snapshot / MODEL_RECEIPT
    if receipt.is_symlink() or not receipt.is_file():
        raise ValueError("host_snapshot_provenance_missing")
    value = json.loads(receipt.read_text())
    if (
        not isinstance(value, dict)
        or type(value.get("schema_version")) is not int
        or value.get("schema_version") != 1
        or value.get("model") != model
        or value.get("revision") != revision
    ):
        raise ValueError("host_snapshot_provenance_mismatch")
    if value.get("files") != payload_hashes(snapshot):
        raise ValueError("host_snapshot_provenance_hash_mismatch")


def snapshot_ready(snapshot, *, provenance=True, profile=None, identity=None):
    data_path(snapshot)
    model, revision = identity or (
        (profile.model, profile.revision) if profile else (MODEL, REVISION)
    )
    if profile:
        profile.validate_snapshot(snapshot)
    for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
        if not (snapshot / name).is_file() or not (snapshot / name).stat().st_size:
            raise ValueError("host_snapshot_incomplete")
    snapshot_weights(snapshot)
    if provenance:
        snapshot_provenance(snapshot, model, revision)


def native_metadata(
    python, snapshot, code_root, env, profile=None, functiongemma=False
):
    metadata = (
        FUNCTIONGEMMA_METADATA
        if functiongemma
        else (GEMMA_METADATA if profile else METADATA)
    )
    command = [python, "-c", metadata, str(snapshot)]
    if profile:
        command.append(json.dumps(profile.identity()))
    value = json.loads(run(command, cwd=code_root, env=env))
    if (
        not isinstance(value, dict)
        or not value.get("config.json")
        or not value.get("tokenizer_config.json")
    ):
        raise ValueError("host_snapshot_metadata_invalid")
    return value


def verify_snapshot_metadata(args, python, env):
    profile = model_profile(args)
    receipt = json.loads((args.snapshot / MODEL_RECEIPT).read_text())
    if receipt.get("native_snapshot_metadata") != native_metadata(
        python, args.snapshot, args.code_root, env, profile, args.functiongemma
    ):
        raise ValueError("host_snapshot_native_metadata_mismatch")


@contextlib.contextmanager
def component_lock(root):
    import fcntl

    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = root / "gpu.lock"
    if path.is_symlink():
        raise ValueError("host_gpu_lock_symlink")
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("host_component_busy") from None
        yield
    finally:
        os.close(descriptor)


def load_json(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("host_configuration_invalid")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("host_configuration_invalid")
    return value


def publish(path, text, *, executable=False):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent
    ) as stream:
        stream.write(text)
        stream.flush()
        if executable:
            os.fchmod(stream.fileno(), 0o700)
        os.fsync(stream.fileno())
        os.link(stream.name, path)


def verify_provisioning(args, result):
    pin = {
        key: result[key] for key in ("code_root", "commit", "core_root", "core_commit")
    }
    expected = {
        "worker_python": result["worker_python"],
        "snapshot": result["snapshot"],
        "admission_db": str(args.admission_db),
        "code_root": result["core_root"],
    }
    receipt = args.root / PROVISION_RECEIPT
    host_file = args.root / "host.json"
    wrapper = args.root / "rpc-python"
    for path in (receipt, host_file, wrapper):
        if path.is_symlink():
            raise ValueError("host_configuration_symlink")
    receipt_present = receipt.exists()
    if receipt_present:
        if load_json(receipt) != {"schema_version": 1, **pin, "host": expected}:
            raise ValueError("host_provision_pin_conflict")
    elif host_file.exists() or wrapper.exists():
        raise ValueError("host_legacy_component_preserved")
    if host_file.exists():
        host = load_json(host_file)
        if (
            host.get("schema_version") != 1
            or host.get("execution") != "remote"
            or not host.get("host_id")
            or any(host.get(key) != value for key, value in expected.items())
        ):
            raise ValueError("host_configuration_conflict")
    return pin, expected, receipt_present


def launcher_text(args, python):
    code = [str(args.code_root), str(args.core_root)]
    lines = ["#!/bin/sh", "set -eu"]
    for root, commit in zip(code, (args.commit, args.core_commit), strict=True):
        checkout = shlex.quote(root)
        lines.extend(
            (
                f"head=$(git -C {checkout} rev-parse --verify HEAD)",
                f'test "$head" = {commit}',
                f"changes=$(git -C {checkout} status --porcelain)",
                'test -z "$changes"',
            )
        )
    lines.extend(
        (
            "export PYTHONPATH=" + shlex.quote(os.pathsep.join(code)),
            "export ENV_FILE=/dev/null PYTHONNOUSERSITE=1 PYTHONSAFEPATH=1 PYTHONDONTWRITEBYTECODE=1",
            "export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1",
            "unset PYTHONHOME PYTHONSTARTUP",
            'if [ "$#" -ge 2 ] && [ "$1" = -m ]; then',
            '    case "$2" in',
        )
    )
    for legacy, academy in RPC_MODULES.items():
        lines.append(f'        {legacy}) shift 2; set -- -m {academy} "$@" ;;')
    lines.extend(("    esac", "fi", f'exec {shlex.quote(python)} "$@"', ""))
    return "\n".join(lines)


def apply(args):
    result = plan(args)
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("host_platform_mismatch")
    verify_provisioning(args, result)
    snapshot_ready(
        args.snapshot, profile=model_profile(args), identity=model_identity(args)
    )
    with component_lock(args.root):
        prepare_component(args, result)
    return result


def prepare_component(args, result):
    env = environment(args)
    pin, expected, receipt_present = verify_provisioning(args, result)
    python = result["worker_python"]
    wrapper = args.root / "rpc-python"
    text = launcher_text(args, python)
    if wrapper.exists() and (
        not wrapper.is_file()
        or not os.access(wrapper, os.X_OK)
        or wrapper.read_text(encoding="utf-8") != text
    ):
        raise ValueError("host_rpc_wrapper_conflict")
    run(
        ["nvidia-smi", "--query-gpu=uuid,driver_version", "--format=csv,noheader"],
        cwd=args.code_root,
    )
    existing = args.venv.parent
    while not existing.exists():
        existing = existing.parent
    if shutil.disk_usage(existing).free < 10 * 1024**3:
        raise ValueError("host_insufficient_disk")
    runtime = args.python
    if args.uv:
        run(
            [str(args.uv), "python", "install", PYTHON],
            cwd=args.code_root,
            env=env,
            timeout=1800,
        )
        runtime = executable(
            run(
                [str(args.uv), "python", "find", "--managed-python", PYTHON],
                cwd=args.code_root,
                env=env,
            )
        )
    observed = run(
        [str(runtime), "-I", "-c", "import platform; print(platform.python_version())"],
        cwd=args.code_root,
        env=env,
    )
    if observed != PYTHON:
        raise ValueError("host_python_version_mismatch")
    if not receipt_present:
        publish(
            args.root / PROVISION_RECEIPT,
            json.dumps({"schema_version": 1, **pin, "host": expected}, indent=2) + "\n",
        )
    host_file = args.root / "host.json"
    if not args.venv.exists():
        args.venv.parent.mkdir(parents=True, exist_ok=True)
        run(
            [str(runtime), "-I", "-m", "venv", str(args.venv)],
            cwd=args.code_root,
            env=env,
        )
    elif not (args.venv / "pyvenv.cfg").is_file():
        raise ValueError("host_venv_invalid")
    python = str(args.venv / "bin/python")
    if (
        run(
            [python, "-I", "-c", "import platform; print(platform.python_version())"],
            cwd=args.code_root,
            env=env,
        )
        != PYTHON
    ):
        raise ValueError("host_venv_version_mismatch")
    run(
        [
            python,
            "-m",
            "pip",
            "install",
            "--require-hashes",
            "--only-binary=:all:",
            "-r",
            str(args.code_root / LOCK),
            "-r",
            str(args.code_root / CONTROL),
        ],
        cwd=args.code_root,
        env=env,
        timeout=3600,
    )
    run(
        [
            python,
            "-m",
            CONTROL_MODULE + ".remote_env",
            "--code-root",
            str(args.core_root),
        ],
        cwd=args.code_root,
        env=env,
    )
    verify_snapshot_metadata(args, python, env)
    if not host_file.exists():
        run(
            [
                python,
                "-m",
                CONTROL_MODULE + ".cli",
                "host-init",
                "--root",
                str(args.root),
                "--worker-python",
                python,
                "--snapshot",
                str(args.snapshot),
                "--admission-db",
                str(args.admission_db),
                "--code-root",
                str(args.core_root),
            ],
            cwd=args.code_root,
            env=env,
        )
    if not wrapper.exists():
        publish(wrapper, text, executable=True)
    result["prepared"] = True
    result["lock_sha256"] = hashlib.sha256(
        (args.code_root / LOCK).read_bytes()
    ).hexdigest()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = apply(args) if args.apply else plan(args)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "host_preparation_failed",
                    "type": type(error).__name__,
                }
            )
        )
        return 1
    print(json.dumps({"ok": True, "result": result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
