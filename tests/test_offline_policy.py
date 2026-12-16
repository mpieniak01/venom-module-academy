"""Verify transport isolation without resolving or contacting a provider."""

import errno
import os
import socket
import subprocess
import sys

import pytest


@pytest.mark.parametrize("family", [socket.AF_INET, socket.AF_INET6])
def test_ip_socket_creation_denied(family):
    with pytest.raises(PermissionError) as error:
        socket.socket(family, socket.SOCK_STREAM)
    assert error.value.errno == errno.EPERM


def test_filter_survives_exec_without_pytest_or_environment():
    code = """
import errno, socket
try:
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
except PermissionError as exc:
    assert exc.errno == errno.EPERM
else:
    raise AssertionError('socket creation permitted')
"""
    subprocess.run([sys.executable, "-I", "-c", code], env={}, check=True, timeout=10)


@pytest.mark.parametrize("name", ["ssh", "vastai", "curl", "docker", "systemd-run"])
def test_provider_executables_never_start(tmp_path, name):
    with pytest.raises(AssertionError, match="requires a fake transport"):
        subprocess.run([tmp_path / name, "--help"], check=True)


def test_provider_credentials_are_not_inherited():
    assert os.environ["ENV_FILE"] == os.devnull
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert not any(
        os.environ.get(key)
        for key in (
            "VAST_API_KEY",
            "OPENROUTER_API_KEY",
            "OPENAI_API_KEY",
            "SSH_AUTH_SOCK",
            "ACADEMY_GEMMA_APPROVED_PLAN",
        )
    )
