import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from venom_module_academy import lifecycle

from venom_core.services.module_registry import include_optional_api_routers
from venom_core.version import MODULE_RUNTIME_VERSION

MODULE_ROOT = Path(__file__).resolve().parents[1]
ACADEMY_STATUS = "/api/v1/academy/status"


def create_host(*, configured=True, enabled=True) -> FastAPI:
    app = FastAPI(title="Venom API", version="1.11.0")

    @app.get("/health")
    def health():
        return {"ok": True}

    config = SimpleNamespace(
        ENABLE_ACADEMY=enabled,
        CORE_RUNTIME_VERSION=MODULE_RUNTIME_VERSION,
        API_OPTIONAL_MODULES=(
            f"manifest:{MODULE_ROOT / 'module.json'}" if configured else ""
        ),
    )
    included = include_optional_api_routers(app, config)
    assert included == (["academy"] if configured and enabled else [])
    return app


def test_manifest_preserves_all_legacy_operations_and_schemas():
    app = create_host()
    openapi = app.openapi()
    legacy = json.loads((MODULE_ROOT / "openapi/academy-v1.json").read_text())
    assert len(legacy["paths"]) == 59
    assert sum(map(len, legacy["paths"].values())) == 62
    module_paths = {
        path: operations
        for path, operations in openapi["paths"].items()
        if path != "/health"
    }
    prepare = module_paths.pop(
        "/api/v1/academy/experiments/campaigns/remote/text/{campaign_id}/prepare"
    )
    assert set(prepare) == {"post"}
    parameters = {param["name"]: param for param in prepare["post"]["parameters"]}
    assert set(parameters) == {"campaign_id", "action"}
    assert parameters["campaign_id"]["in"] == "path"
    assert parameters["action"]["in"] == "query"
    assert parameters["action"]["schema"]["default"] == "run"
    assert module_paths == legacy["paths"]
    assert openapi["components"] == legacy["components"]


def test_academy_is_optional():
    for app in [create_host(configured=False), create_host(enabled=False)]:
        with TestClient(app) as client:
            assert client.get("/health").json() == {"ok": True}
            assert client.get(ACADEMY_STATUS).status_code == 404


def test_slow_initialization_and_shutdown_do_not_own_the_core(monkeypatch, tmp_path):
    started = threading.Event()
    release = threading.Event()
    close_client = Mock()
    shutdown = AsyncMock()
    services = lifecycle.AcademyServices(
        professor=Mock(),
        curator=Mock(),
        habitat=SimpleNamespace(client=SimpleNamespace(close=close_client)),
        self_learning=SimpleNamespace(shutdown=shutdown),
    )
    context = lifecycle.AcademyHostContext(
        settings=SimpleNamespace(STORAGE_PREFIX=tmp_path),
        lessons_store=object(),
        vector_store=object(),
        model_manager=object(),
        get_kernel=Mock(side_effect=[None, object()]),
    )
    app = create_host()
    app.state.academy_host_context = context
    core_provider = object()
    app.state.operator_task_providers = {"other": core_provider}

    def build(received_context, _kernel):
        assert received_context is context
        started.set()
        assert release.wait(5)
        return services

    monkeypatch.setattr(lifecycle, "_build_services", build)
    monkeypatch.setattr(lifecycle, "create_campaign_operator_provider", object)

    try:
        with TestClient(app) as client:
            assert started.wait(5)
            assert client.get("/health").json() == {"ok": True}
            assert client.get(ACADEMY_STATUS).status_code == 503
            assert "academy" not in app.state.operator_task_providers
            release.set()
            record = app.state.optional_module_diagnostics[0]
            deadline = time.monotonic() + 5
            while record["state"] == "initializing" and time.monotonic() < deadline:
                time.sleep(0.01)
            assert record["reason_code"] == "academy_ready"
            assert "academy" in app.state.operator_task_providers
    finally:
        release.set()

    assert context.get_kernel.call_count == 2
    assert app.state.operator_task_providers == {"other": core_provider}
    shutdown.assert_awaited_once()
    close_client.assert_called_once()


def test_existing_academy_controller_is_preserved():
    app = create_host()
    legacy = object()
    app.state.operator_task_providers = {"academy": legacy}
    with TestClient(app) as client:
        assert client.get(ACADEMY_STATUS).status_code == 503
        assert client.get("/health").json() == {"ok": True}
    assert app.state.operator_task_providers == {"academy": legacy}


def test_shutdown_while_building_never_publishes_worker_dependencies(monkeypatch):
    async def exercise():
        started = threading.Event()
        release = threading.Event()
        closed = threading.Event()
        app = create_host()
        app.state.academy_host_context = SimpleNamespace(get_kernel=object)

        def build(*_):
            started.set()
            assert release.wait(5)
            return lifecycle.AcademyServices(
                professor=None,
                curator=None,
                habitat=SimpleNamespace(client=SimpleNamespace(close=closed.set)),
                self_learning=None,
            )

        monkeypatch.setattr(lifecycle, "_build_services", build)
        try:
            async with lifecycle.lifespan(app):
                assert await asyncio.to_thread(started.wait, 5)
        finally:
            release.set()
        assert await asyncio.to_thread(closed.wait, 5)
        assert not hasattr(app.state, "operator_task_providers")

    asyncio.run(exercise())
