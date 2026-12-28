import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from app import main
from fastapi.testclient import TestClient

HTTP_UNPROCESSABLE_ENTITY = 422
HTTP_INTERNAL_SERVER_ERROR = 500
HTTP_FORBIDDEN = 403
HTTP_SERVICE_UNAVAILABLE = 503
HTTP_OK = 200
WEBHOOK_TOKEN = "test-alertmanager-token"
ADMIN_HEADERS = {
    "Authorization": "Bearer test-admin-token",
    "X-Operator-Role": "admin",
}

client = TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def configure_auth_tokens(monkeypatch):
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_TOKEN", WEBHOOK_TOKEN)
    monkeypatch.setenv("HITL_ADMIN_TOKEN", "test-admin-token")
    monkeypatch.setenv("HITL_HMAC_KEY", "unit-test-hmac-key-" + "x" * 40)


def test_invalid_alert_severity_does_not_reserve_active_alert():
    response = client.post(
        "/webhook/alert",
        headers={"Authorization": f"Bearer {WEBHOOK_TOKEN}"},
        json={
            "alerts": [
                {
                    "labels": {
                        "alertname": "InvalidSeverity",
                        "severity": "emergency",
                        "service": "api-gateway",
                        "fingerprint": "fp-invalid-severity",
                    },
                    "annotations": {},
                }
            ]
        },
    )

    assert response.status_code == HTTP_UNPROCESSABLE_ENTITY
    assert "fp-invalid-severity" not in main._active_alerts


def test_triage_exception_releases_active_alert(monkeypatch):
    async def fail_triage(alert, context):
        raise RuntimeError

    monkeypatch.setattr(main, "triage_incident", fail_triage)
    response = client.post(
        "/webhook/alert",
        headers={"Authorization": f"Bearer {WEBHOOK_TOKEN}"},
        json={
            "alerts": [
                {
                    "labels": {
                        "alertname": "TriageFailure",
                        "severity": "critical",
                        "service": "api-gateway",
                        "fingerprint": "fp-triage-failure",
                    },
                    "annotations": {},
                }
            ]
        },
    )

    assert response.status_code == HTTP_INTERNAL_SERVER_ERROR
    assert "fp-triage-failure" not in main._active_alerts


def test_alert_webhook_rejects_missing_authentication():
    response = client.post("/webhook/alert", json={"alerts": []})

    assert response.status_code == HTTP_FORBIDDEN


def test_alert_webhook_fails_closed_when_token_is_not_configured(monkeypatch):
    monkeypatch.delenv("ALERTMANAGER_WEBHOOK_TOKEN")
    monkeypatch.delenv("ALERTMANAGER_WEBHOOK_TOKEN_FILE", raising=False)

    response = client.post(
        "/webhook/alert",
        headers={"Authorization": f"Bearer {WEBHOOK_TOKEN}"},
        json={"alerts": []},
    )

    assert response.status_code == HTTP_SERVICE_UNAVAILABLE


def test_alert_webhook_reads_token_from_configured_file(monkeypatch, tmp_path):
    token_file = tmp_path / "webhook-token"
    token_file.write_text(WEBHOOK_TOKEN, encoding="utf-8")
    monkeypatch.delenv("ALERTMANAGER_WEBHOOK_TOKEN")
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_TOKEN_FILE", str(token_file))

    response = client.post(
        "/webhook/alert",
        headers={"Authorization": f"Bearer {WEBHOOK_TOKEN}"},
        json={"alerts": []},
    )

    assert response.status_code == HTTP_OK


def test_active_alerts_and_dedupe_require_admin_authentication():
    unauthorized_list = client.get("/active-alerts")
    unauthorized_dedupe = client.post("/webhook/alert/dedupe/fp-private")

    assert unauthorized_list.status_code == HTTP_FORBIDDEN
    assert unauthorized_dedupe.status_code == HTTP_FORBIDDEN

    authorized_list = client.get("/active-alerts", headers=ADMIN_HEADERS)
    assert authorized_list.status_code == HTTP_OK


def test_resolved_alert_clears_active_alert_without_triage(monkeypatch):
    fingerprint = "fp-resolved"
    main._active_alerts[fingerprint] = {"labels": {"fingerprint": fingerprint}}

    async def fail_if_triaged(alert, context):
        pytest.fail("Resolved alerts must not trigger triage")

    monkeypatch.setattr(main, "triage_incident", fail_if_triaged)
    response = client.post(
        "/webhook/alert",
        headers={"Authorization": f"Bearer {WEBHOOK_TOKEN}"},
        json={
            "alerts": [
                {
                    "status": "resolved",
                    "labels": {
                        "alertname": "Recovered",
                        "severity": "warning",
                        "service": "api-gateway",
                        "fingerprint": fingerprint,
                    },
                    "annotations": {},
                }
            ]
        },
    )

    assert response.status_code == HTTP_OK
    assert response.json()["results"][0]["status"] == "resolved"
    assert fingerprint not in main._active_alerts
