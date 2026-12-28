import hashlib
import hmac
import json
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from app.crew import triage_incident
from app.db import close_db, init_db
from app.hitl_gateway import app as hitl_app
from app.hitl_gateway import bearer_token, require_operator
from app.models import Alert, AlertSeverity
from app.telemetry import (
    AGENT_ACTIVE_ALERTS,
    AGENT_TRIAGE_DURATION_SECONDS,
    AGENT_TRIAGE_RUNS_TOTAL,
    metrics_content_type,
    metrics_output,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    try:
        yield
    finally:
        await close_db()


app = FastAPI(title="SRE Agent Engine", lifespan=lifespan)
app.mount("/hitl", hitl_app)

_active_alerts: dict[str, dict[str, Any]] = {}


class AlertmanagerAlert(BaseModel):
    labels: dict[str, str]
    annotations: dict[str, str] = Field(default_factory=dict)
    status: Literal["firing", "resolved"] = "firing"

    model_config = ConfigDict(extra="ignore")


class AlertmanagerWebhook(BaseModel):
    alerts: list[AlertmanagerAlert]


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics():
    return PlainTextResponse(metrics_output(), media_type=metrics_content_type())


def _require_alertmanager(authorization: str | None) -> None:
    expected_token = os.environ.get("ALERTMANAGER_WEBHOOK_TOKEN")
    if not expected_token:
        token_file = os.environ.get("ALERTMANAGER_WEBHOOK_TOKEN_FILE")
        if token_file:
            expected_token = Path(token_file).read_text(encoding="utf-8").strip()
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Alert webhook authentication is not configured",
        )

    token = bearer_token(authorization)
    if not token or not hmac.compare_digest(token, expected_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")


@app.post("/webhook/alert")
async def webhook_alert(
    body: AlertmanagerWebhook,
    authorization: str | None = Header(default=None),
):
    _require_alertmanager(authorization)
    results = []
    for incoming_alert in body.alerts:
        alert_payload = incoming_alert.model_dump(mode="json")
        labels = incoming_alert.labels
        annotations = incoming_alert.annotations

        fingerprint = (
            labels.get("fingerprint")
            or hashlib.sha256(json.dumps(alert_payload, sort_keys=True).encode()).hexdigest()[:16]
        )

        if incoming_alert.status == "resolved":
            if _active_alerts.pop(fingerprint, None) is not None:
                AGENT_ACTIVE_ALERTS.dec()
            results.append(
                {"fingerprint": fingerprint, "status": "resolved", "incident_id": fingerprint}
            )
            continue

        # Dedupe: skip if already actively triaging this alert
        if fingerprint in _active_alerts:
            results.append(
                {"fingerprint": fingerprint, "status": "duplicate", "incident_id": fingerprint}
            )
            continue

        try:
            severity = AlertSeverity(labels.get("severity", "warning"))
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Unsupported alert severity",
            ) from exc

        alert = Alert(
            alertname=labels.get("alertname", "unknown"),
            severity=severity,
            service=labels.get("service", "unknown"),
            namespace=labels.get("namespace", "ai-sre"),
            started_at=datetime.now(UTC),
            fingerprint=fingerprint,
            labels=labels,
            annotations=annotations,
            raw=alert_payload,
        )
        _active_alerts[fingerprint] = alert_payload
        AGENT_ACTIVE_ALERTS.inc()

        try:
            with AGENT_TRIAGE_DURATION_SECONDS.labels(status="started").time():
                state = await triage_incident(
                    {
                        "alertname": alert.alertname,
                        "severity": alert.severity.value,
                        "service": alert.service,
                        "started_at": alert.started_at.isoformat(),
                        "fingerprint": alert.fingerprint,
                    },
                    context={},
                )
        except Exception:
            _active_alerts.pop(fingerprint, None)
            AGENT_ACTIVE_ALERTS.dec()
            raise

        if state.get("status") in {"triage_incomplete", "hitl_failed"}:
            _active_alerts.pop(fingerprint, None)
            AGENT_ACTIVE_ALERTS.dec()

        AGENT_TRIAGE_RUNS_TOTAL.labels(status=state.get("status", "unknown")).inc()

        results.append(
            {
                "fingerprint": fingerprint,
                "status": state.get("status"),
                "incident_id": fingerprint,
                "remediation_request_id": state.get("remediation_request_id"),
                "rca": state.get("rca_markdown"),
                "error": state.get("error"),
            }
        )

    return {"received": len(results), "results": results}


@app.post("/webhook/alert/dedupe/{fingerprint}")
async def dedupe_alert(
    fingerprint: str,
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
):
    require_operator(x_operator_role, authorization)
    if _active_alerts.pop(fingerprint, None) is not None:
        AGENT_ACTIVE_ALERTS.dec()
        return {"status": "cleared", "fingerprint": fingerprint}
    return {"status": "not_active", "fingerprint": fingerprint}


@app.get("/active-alerts")
async def active_alerts(
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
):
    require_operator(x_operator_role, authorization)
    return {"active": list(_active_alerts.keys())}
