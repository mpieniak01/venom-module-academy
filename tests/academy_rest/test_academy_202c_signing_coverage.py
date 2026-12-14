"""Academy routes for chat signatures and training declarations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException


from venom_core.services.adapter_metadata_service import ADAPTER_NOT_FOUND_DETAIL
from venom_module_academy.api.routes import academy_history, academy_training
from venom_module_academy.services.academy import route_handlers

from ._wiring import academy_client


class _Logger:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def info(self, *_a: Any, **_kw: Any) -> None:
        pass

    def warning(self, *_a: Any, **_kw: Any) -> None:
        pass

    def error(self, msg: str, *_a: Any, **_kw: Any) -> None:
        self.errors.append(msg)


@dataclass
class _AcademyRouteError(Exception):
    status_code: int
    detail: Any

    def __str__(self) -> str:
        return str(self.detail)


def _build_academy(*, manager: Any = None) -> Any:
    acad = SimpleNamespace()
    acad.logger = _Logger()
    acad.AcademyRouteError = _AcademyRouteError
    acad._to_http_exception = lambda e: HTTPException(
        status_code=e.status_code, detail=e.detail
    )
    acad._ensure_academy_enabled = lambda: None
    acad.require_localhost_request = lambda _req: None
    acad._get_model_manager = lambda: manager
    return acad


# route_handlers: sign_adapter_for_chat_handler
# ---------------------------------------------------------------------------


def test_sign_handler_success() -> None:
    manager = object()
    academy = _build_academy(manager=manager)
    expected = {
        "success": True,
        "adapter_id": "a1",
        "signature": {"runtime_id": "ollama"},
    }
    academy.academy_models = SimpleNamespace(
        sign_adapter_for_chat=Mock(return_value=expected)
    )
    result = route_handlers.sign_adapter_for_chat_handler(
        adapter_id="a1",
        request=SimpleNamespace(
            runtime_id="ollama",
            model_id="gemma3:latest",
            signer="ci",
            conversion_mode="none",
        ),
        req=SimpleNamespace(),
        academy=academy,
    )
    assert result == expected


def test_sign_handler_no_manager_raises_503() -> None:
    academy = _build_academy(manager=None)
    prepared_request = SimpleNamespace(runtime_id="ollama")
    prepared_req = SimpleNamespace()
    with pytest.raises(HTTPException) as exc:
        route_handlers.sign_adapter_for_chat_handler(
            adapter_id="a1", request=prepared_request, req=prepared_req, academy=academy
        )
    assert exc.value.status_code == 503


def test_sign_handler_empty_runtime_raises_400() -> None:
    academy = _build_academy(manager=object())
    academy.academy_models = SimpleNamespace(sign_adapter_for_chat=Mock())
    prepared_request_2 = SimpleNamespace(
        runtime_id="", model_id=None, signer=None, conversion_mode="none"
    )
    prepared_req_2 = SimpleNamespace()
    with pytest.raises(HTTPException) as exc:
        route_handlers.sign_adapter_for_chat_handler(
            adapter_id="a1",
            request=prepared_request_2,
            req=prepared_req_2,
            academy=academy,
        )
    assert exc.value.status_code == 400
    assert exc.value.detail["reason_code"] == "ADAPTER_SIGNATURE_RUNTIME_REQUIRED"


def test_sign_handler_file_not_found_exact_message_raises_404() -> None:
    academy = _build_academy(manager=object())
    academy.academy_models = SimpleNamespace(
        sign_adapter_for_chat=Mock(
            side_effect=FileNotFoundError(ADAPTER_NOT_FOUND_DETAIL)
        )
    )
    prepared_request_3 = SimpleNamespace(
        runtime_id="ollama", model_id=None, signer=None, conversion_mode="none"
    )
    prepared_req_3 = SimpleNamespace()
    with pytest.raises(HTTPException) as exc:
        route_handlers.sign_adapter_for_chat_handler(
            adapter_id="missing",
            request=prepared_request_3,
            req=prepared_req_3,
            academy=academy,
        )
    assert exc.value.status_code == 404
    assert exc.value.detail == ADAPTER_NOT_FOUND_DETAIL


def test_sign_handler_file_not_found_other_message_raises_500() -> None:
    academy = _build_academy(manager=object())
    academy.academy_models = SimpleNamespace(
        sign_adapter_for_chat=Mock(side_effect=FileNotFoundError("/nonexistent/path"))
    )
    prepared_request_4 = SimpleNamespace(
        runtime_id="ollama", model_id=None, signer=None, conversion_mode="none"
    )
    prepared_req_4 = SimpleNamespace()
    with pytest.raises(HTTPException) as exc:
        route_handlers.sign_adapter_for_chat_handler(
            adapter_id="a1",
            request=prepared_request_4,
            req=prepared_req_4,
            academy=academy,
        )
    assert exc.value.status_code == 500


def test_sign_handler_generic_exception_raises_500() -> None:
    academy = _build_academy(manager=object())
    academy.academy_models = SimpleNamespace(
        sign_adapter_for_chat=Mock(side_effect=RuntimeError("db exploded"))
    )
    prepared_request_5 = SimpleNamespace(
        runtime_id="ollama", model_id=None, signer=None, conversion_mode="none"
    )
    prepared_req_5 = SimpleNamespace()
    with pytest.raises(HTTPException) as exc:
        route_handlers.sign_adapter_for_chat_handler(
            adapter_id="a1",
            request=prepared_request_5,
            req=prepared_req_5,
            academy=academy,
        )
    assert exc.value.status_code == 500
    assert exc.value.detail["reason_code"] == "ADAPTER_SIGNATURE_FAILED"
    assert academy.logger.errors  # error was logged


def test_sign_handler_academy_route_error_re_raised_as_http() -> None:
    err = _AcademyRouteError(status_code=503, detail="academy offline")
    academy = _build_academy(manager=object())
    academy._ensure_academy_enabled = lambda: (_ for _ in ()).throw(err)
    prepared_request_6 = SimpleNamespace(runtime_id="ollama")
    prepared_req_6 = SimpleNamespace()
    with pytest.raises(HTTPException) as exc:
        route_handlers.sign_adapter_for_chat_handler(
            adapter_id="a1",
            request=prepared_request_6,
            req=prepared_req_6,
            academy=academy,
        )
    assert exc.value.status_code == 503


# ---------------------------------------------------------------------------
# route_handlers: _prepare_adapter_activation – require_chat_signature branch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_prepare_activation_calls_ensure_signed_when_required() -> None:
    ensure_mock = Mock()
    academy = _build_academy(manager=object())
    academy.academy_models = SimpleNamespace(
        validate_adapter_runtime_compatibility=AsyncMock(return_value=None),
        ensure_adapter_signed_for_chat=ensure_mock,
    )
    request = SimpleNamespace(
        adapter_id="a1",
        adapter_path="/tmp/a1",
        runtime_id="ollama",
        model_id="gemma3:latest",
        deploy_to_chat_runtime=True,
        require_chat_signature=True,
    )
    await route_handlers._prepare_adapter_activation(
        academy=academy,
        manager=object(),
        request=request,
        requested_runtime_id="ollama",
    )
    ensure_mock.assert_called_once_with(
        adapter_id="a1",
        runtime_id="ollama",
        model_id="gemma3:latest",
    )


@pytest.mark.asyncio
async def test_prepare_activation_skips_ensure_when_not_required() -> None:
    ensure_mock = Mock()
    academy = _build_academy(manager=object())
    academy.academy_models = SimpleNamespace(
        validate_adapter_runtime_compatibility=AsyncMock(return_value=None),
        ensure_adapter_signed_for_chat=ensure_mock,
    )
    request = SimpleNamespace(
        adapter_id="a1",
        adapter_path="/tmp/a1",
        runtime_id="ollama",
        model_id="gemma3:latest",
        deploy_to_chat_runtime=True,
        require_chat_signature=False,
    )
    await route_handlers._prepare_adapter_activation(
        academy=academy,
        manager=object(),
        request=request,
        requested_runtime_id="ollama",
    )
    ensure_mock.assert_not_called()


# ---------------------------------------------------------------------------
# academy_history: ONNX conversion plan + auto_sign branches
# ---------------------------------------------------------------------------


def test_save_adapter_metadata_writes_onnx_conversion_plan(tmp_path: Path) -> None:
    adapter_path = tmp_path / "job-onnx" / "adapter"
    adapter_path.parent.mkdir(parents=True)
    adapter_path.write_text("weights", encoding="utf-8")
    job = {
        "job_id": "job-onnx",
        "base_model": "gemma-3-4b-it",
        "parameters": {
            "runtime_id": "vllm",
            "onnx_conversion_mode": "merge_export",
        },
        "started_at": "2026-01-01T00:00:00",
        "finished_at": "2026-01-01T00:10:00",
    }
    academy_history.save_adapter_metadata(job, adapter_path)
    metadata = json.loads(
        (adapter_path.parent / "metadata.json").read_text(encoding="utf-8")
    )
    plan = metadata.get("onnx_conversion_plan", {})
    assert plan.get("mode") == "merge_export"
    assert plan.get("status") == "planned"
    assert plan.get("target_runtime") == "onnx"


def test_save_adapter_metadata_auto_sign_writes_chat_signature(
    tmp_path: Path,
) -> None:
    adapter_path = tmp_path / "job-signed" / "adapter"
    adapter_path.parent.mkdir(parents=True)
    adapter_path.write_text("weights", encoding="utf-8")
    job = {
        "job_id": "job-signed",
        "base_model": "gemma-3-4b-it",
        "parameters": {
            "runtime_id": "vllm",
            "auto_sign_for_chat": True,
            "chat_signer": "ci-runner",
            "chat_target_model_id": "gemma3:latest",
        },
        "started_at": "2026-01-01T00:00:00",
        "finished_at": "2026-01-01T00:10:00",
    }
    academy_history.save_adapter_metadata(job, adapter_path)
    metadata = json.loads(
        (adapter_path.parent / "metadata.json").read_text(encoding="utf-8")
    )
    sig = metadata.get("chat_signature", {})
    assert sig.get("signed") is True
    assert sig.get("signer") == "ci-runner"
    assert sig.get("runtime_id") == "vllm"


# ---------------------------------------------------------------------------
# academy_training: allow_indirect_onnx_path + build_job_record new fields
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_validate_runtime_allows_onnx_with_indirect_path_set() -> None:
    # Must not raise; ONNX is accepted when indirect path is allowed
    await academy_training.validate_runtime_compatibility_for_base_model(
        base_model="gemma-3-4b-it",
        runtime_id="onnx",
        allow_indirect_onnx_path=True,
    )


def test_build_job_record_includes_onnx_and_sign_fields(tmp_path: Path) -> None:
    from venom_module_academy.api.routes.academy_training import build_job_record

    request = SimpleNamespace(
        runtime_id="vllm",
        onnx_conversion_mode="merge_export",
        auto_sign_for_chat=True,
        chat_signer="ci",
        chat_target_model_id="gemma3:latest",
        lora_rank=8,
        learning_rate=0.0002,
        num_epochs=2,
        batch_size=1,
        max_seq_length=1024,
    )
    record = build_job_record(
        dataset_path="/tmp/ds.jsonl",
        base_model="gemma-3-4b-it",
        output_dir=tmp_path / "output",
        request=request,
    )
    params = record["parameters"]
    assert params["onnx_conversion_mode"] == "merge_export"
    assert params["auto_sign_for_chat"] is True
    assert params["chat_signer"] == "ci"
    assert params["chat_target_model_id"] == "gemma3:latest"


# ---------------------------------------------------------------------------
# API endpoint: POST /adapters/{adapter_id}/sign
# ---------------------------------------------------------------------------


@patch("venom_core.config.SETTINGS")
def test_sign_adapter_endpoint_returns_200_on_success(
    mock_settings: Any, tmp_path: Path
) -> None:
    mock_settings.ENABLE_ACADEMY = True
    mock_settings.ACADEMY_MODELS_DIR = str(tmp_path / "models")
    with academy_client() as client:
        with patch(
            "venom_module_academy.api.routes.academy.academy_route_handlers"
            ".sign_adapter_for_chat_handler",
            return_value={
                "success": True,
                "adapter_id": "a1",
                "signature": {"runtime_id": "ollama", "signed": True},
            },
        ):
            response = client.post(
                "/api/v1/academy/adapters/a1/sign",
                json={"runtime_id": "ollama", "model_id": "gemma3:latest"},
            )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["adapter_id"] == "a1"


@patch("venom_core.config.SETTINGS")
def test_sign_adapter_endpoint_returns_422_when_runtime_id_missing(
    mock_settings: Any,
) -> None:
    mock_settings.ENABLE_ACADEMY = True
    with academy_client() as client:
        response = client.post(
            "/api/v1/academy/adapters/a1/sign",
            json={},  # runtime_id is required by AdapterChatSignRequest
        )
    assert response.status_code == 422
