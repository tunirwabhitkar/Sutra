import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_app
from app.models import FaultInjectionRequest


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.setenv("INTERNAL_SECRET", "test-internal-secret")
    return create_app()


@pytest.mark.asyncio
async def test_healthz_returns_200(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] in ("ok", "degraded")
    assert body["service"] == "api-gateway"


@pytest.mark.asyncio
async def test_metrics_returns_200(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_fault_injection_forbidden_without_header(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/fault-injection", json={"fault": "http_500"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_fault_injection_http_500(app_client):
    app_client.state.internal_secret = "test-secret"
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/fault-injection",
            json={"fault": "http_500"},
            headers={"X-Internal-Secret": "test-secret"},
        )
    assert response.status_code == 500


@pytest.mark.parametrize("milliseconds", [-1, 30_001])
def test_fault_injection_latency_is_bounded(milliseconds):
    with pytest.raises(ValidationError):
        FaultInjectionRequest(fault="latency", ms=milliseconds)


@pytest.mark.asyncio
async def test_fault_injection_is_disabled_without_internal_secret(monkeypatch):
    monkeypatch.delenv("INTERNAL_SECRET", raising=False)
    app_client = create_app()
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/fault-injection",
            json={"fault": "http_500"},
            headers={"X-Internal-Secret": "changeme"},
        )

    assert response.status_code == 503
