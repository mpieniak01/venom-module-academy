"""Verify the Academy local-only guard through the host proxy middleware."""

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from venom_core.api.transport_access import TransportAccessMiddleware
from venom_core.config import SETTINGS
from venom_module_academy.api.routes import academy


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(SETTINGS, "VENOM_OPERATOR_ACCESS", "trusted_lan")
    monkeypatch.setattr(
        SETTINGS, "VENOM_LAN_ORIGINS", "http://venom.test:3300,http://localhost:3300"
    )
    app = FastAPI()
    app.add_middleware(TransportAccessMiddleware)

    @app.get("/academy-admin")
    def academy_admin(request: Request):
        try:
            academy.require_localhost_request(request)
        except academy.AcademyRouteError as exc:
            return JSONResponse(
                status_code=exc.status_code, content={"detail": exc.detail}
            )
        return {"ok": True}

    return app


def proxy_headers(address="192.168.1.10", shared="1"):
    return {
        "host": "venom.test:3300",
        "origin": "http://venom.test:3300",
        "x-venom-proxy": "1",
        "x-venom-client-address": address,
        "x-venom-shared-entry": shared,
    }


@pytest.mark.parametrize("profile", ["secure", "trusted_lan"])
@pytest.mark.parametrize("address", [None, "bad", "é", ""])
def test_invalid_metadata_cannot_inherit_academy_local_privileges(
    app, monkeypatch, profile, address
):
    monkeypatch.setattr(SETTINGS, "VENOM_OPERATOR_ACCESS", profile)
    headers = {**proxy_headers(address, "0"), "x-authenticated-user": "admin"}
    if address is None:
        headers.pop("x-venom-client-address")
    if address == "é":
        # ASGI accepts raw header bytes; HTTPX restricts Python str headers to ASCII.
        headers["x-venom-client-address"] = address.encode("utf-8")
    with TestClient(app, client=("127.0.0.1", 12000)) as client:
        assert client.get("/academy-admin", headers=headers).status_code == 403


def test_academy_rejects_shared_loopback_relay(app):
    with TestClient(app, client=("127.0.0.1", 12000)) as client:
        assert client.get("/academy-admin").status_code == 200
        headers = proxy_headers("127.0.0.1")
        headers.update({"host": "localhost:3300", "origin": "http://localhost:3300"})
        assert client.get("/academy-admin", headers=headers).status_code == 403


def test_academy_fails_closed_when_backend_entry_profile_is_misconfigured(app):
    with TestClient(app, client=("127.0.0.1", 12000)) as client:
        headers = proxy_headers("127.0.0.1", "0")
        assert client.get("/academy-admin", headers=headers).status_code == 403
