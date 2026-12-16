"""Offline-only Academy tests, including collection, workers and child processes.

Run Academy in a dedicated Linux pytest process. The kernel filter is inherited
across fork/exec and cannot be removed by a test or a subprocess environment.
"""

import ctypes
import errno
import os
import socket
import sys
from pathlib import Path

import pytest


class _Argument(ctypes.Structure):
    """libseccomp's scmp_arg_cmp ABI."""

    _fields_ = [
        ("arg", ctypes.c_uint),
        ("op", ctypes.c_int),
        ("datum_a", ctypes.c_uint64),
        ("datum_b", ctypes.c_uint64),
    ]


def _isolate_network():
    # Fail before importing any test module if the runner lacks the filter.
    try:
        lib = ctypes.CDLL("libseccomp.so.2")
    except OSError as exc:
        raise pytest.UsageError("Academy tests require Linux and libseccomp2") from exc
    handle = ctypes.c_void_p
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = handle
    lib.seccomp_release.argtypes = [handle]
    lib.seccomp_attr_set.argtypes = [handle, ctypes.c_int, ctypes.c_uint32]
    lib.seccomp_load.argtypes = [handle]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add_array.argtypes = [
        handle,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.POINTER(_Argument),
    ]
    ctx = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise pytest.UsageError("Academy offline filter unavailable")
    try:

        def require(code):
            if code < 0:
                raise pytest.UsageError(f"Academy offline filter failed ({code})")

        require(lib.seccomp_attr_set(ctx, 4, 1))  # SCMP_FLTATR_CTL_TSYNC
        number = lib.seccomp_syscall_resolve_name(b"socket")
        require(number)
        for family in (socket.AF_INET, socket.AF_INET6):
            condition = _Argument(0, 4, family, 0)  # SCMP_CMP_EQ
            require(
                lib.seccomp_rule_add_array(
                    ctx, 0x00050000 | errno.EPERM, number, 1, ctypes.byref(condition)
                )
            )
        require(lib.seccomp_load(ctx))
    finally:
        lib.seccomp_release(ctx)


def _forbid_provider_commands(event, args):
    if event not in {"subprocess.Popen", "os.exec", "os.posix_spawn"}:
        return
    if not isinstance(args[0], (bytes, str, os.PathLike)):
        return
    program = Path(os.fsdecode(args[0])).name
    if program in {
        "ssh",
        "scp",
        "sftp",
        "rsync",
        "curl",
        "wget",
        "vastai",
        "vast",
        "hf",
        "huggingface-cli",
        "docker",
        "podman",
        "systemd-run",
        "openai",
        "openrouter",
    }:
        raise AssertionError(f"Academy requires a fake transport for {program}")


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Refuse mixed sessions before applying process-wide restrictions."""
    directory = Path(__file__).resolve().parent
    for target in config.args:
        path = (config.invocation_params.dir / str(target).split("::", 1)[0]).resolve()
        if path != directory.parent and not path.is_relative_to(directory):
            raise pytest.UsageError(
                "Run Academy separately from host tests: "
                "python -m pytest --import-mode=importlib modules/venom-module-academy/tests"
            )
    _isolate_network()
    sys.addaudithook(_forbid_provider_commands)
    for _key in (
        "VAST_API_KEY",
        "VASTAI_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENROUTER_MANAGEMENT_API_KEY",
        "OPENROUTER_CREDENTIAL_FILE",
        "OPENROUTER_MANAGEMENT_CREDENTIAL_FILE",
        "HF_TOKEN",
        "HUGGING_FACE_HUB_TOKEN",
        "ACADEMY_GEMMA_SSH_CONFIG",
        "ACADEMY_GEMMA_GUARD",
        "ACADEMY_GEMMA_APPROVED_PLAN",
        "SSH_AUTH_SOCK",
    ):
        os.environ.pop(_key, None)
    os.environ.update(
        ENV_FILE=os.devnull,
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        GIT_TERMINAL_PROMPT="0",
    )
    # A host plugin can import Settings before this conftest is discovered.
    settings = getattr(sys.modules.get("venom_core.config"), "SETTINGS", None)
    if settings is not None:
        for field in (
            "VAST_API_KEY",
            "OPENROUTER_API_KEY",
            "OPENAI_API_KEY",
            "OPENROUTER_MANAGEMENT_API_KEY",
            "OPENROUTER_CREDENTIAL_FILE",
            "OPENROUTER_MANAGEMENT_CREDENTIAL_FILE",
        ):
            if hasattr(settings, field):
                setattr(settings, field, type(getattr(settings, field))(""))
