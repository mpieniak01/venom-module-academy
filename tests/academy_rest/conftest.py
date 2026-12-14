from __future__ import annotations

import socket

import pytest

from venom_core.config import SETTINGS
from venom_core.services import model_catalog_projection, runtime_admission
from venom_module_academy.api.routes import academy, academy_self_learning


@pytest.fixture(autouse=True)
def isolated_academy_state(monkeypatch, tmp_path):
    """Give every contract test a fresh host state and no network access."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(SETTINGS, "ENVIRONMENT_ROLE", "dev")
    monkeypatch.setattr(SETTINGS, "STORAGE_PREFIX", "")
    monkeypatch.setenv("VENOM_RUNTIME_STATE_ROOT", str(tmp_path / "runtime"))
    monkeypatch.setenv("MEMORY_ROOT", str(tmp_path / "memory_root"))
    for name in (
        "ACADEMY_TRAINING_DIR",
        "ACADEMY_MODELS_DIR",
        "ACADEMY_USER_DATA_DIR",
        "MEMORY_ROOT",
        "WORKSPACE_ROOT",
        "REPO_ROOT",
    ):
        monkeypatch.setattr(SETTINGS, name, str(tmp_path / name.lower()))
    for name in ("OMNI_NATIVE_TEXT_CATALOG_ROOT", "OMNI_NATIVE_TEXT_ARTIFACT_ROOT"):
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setattr(academy, "JOBS_HISTORY_FILE", tmp_path / "jobs.jsonl")
    monkeypatch.setattr(academy_self_learning, "_self_learning_service", None)
    monkeypatch.setattr(runtime_admission, "_ADMISSION", None)
    for name in ("professor", "dataset_curator", "gpu_habitat", "lessons_store", "model_manager"):
        monkeypatch.setattr(academy, name, None)
        monkeypatch.setattr(academy, "_" + name, None)
    monkeypatch.setattr(model_catalog_projection, "_trainable_model_catalog", None)

    from venom_core.services import (
        openrouter_runtime,
        remote_provider_control,
        vast_chat_connection,
        vast_chat_runtime,
    )

    monkeypatch.setattr(openrouter_runtime, "_STATE", tmp_path / "openrouter")
    monkeypatch.setattr(SETTINGS, "OPENROUTER_CREDENTIAL_FILE", str(tmp_path / "credential"))
    monkeypatch.setattr(remote_provider_control, "_STATE", tmp_path / "provider-control.json")
    monkeypatch.setattr(remote_provider_control, "_CHECKS", {})
    monkeypatch.setattr(vast_chat_runtime, "_SELECTION", tmp_path / "vast-selection.json")
    monkeypatch.setattr(vast_chat_runtime, "_selected", vast_chat_runtime._UNSET)
    monkeypatch.setattr(vast_chat_connection, "ROOT", tmp_path / "vast")
    monkeypatch.setattr(vast_chat_connection, "_connection", None)

    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def local_socket(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise AssertionError("Academy contract tests require a fake network")
        return connect(sock, address)

    def local_socket_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise AssertionError("Academy contract tests require a fake network")
        return connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", local_socket)
    monkeypatch.setattr(socket.socket, "connect_ex", local_socket_ex)
