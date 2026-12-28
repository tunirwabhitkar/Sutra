import hashlib
import hmac
import json
import os
import secrets
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from app.models import RemediationRequest, RemediationRequestStatus, TriageConfig
from app.telemetry import AGENT_TRIAGE_RUNS_TOTAL

app = FastAPI(title="HITL Approval Gateway")

config = TriageConfig()

_requests: dict[str, RemediationRequest] = {}
MIN_HMAC_KEY_BYTES = 32


class HitlConfigurationError(RuntimeError):
    def __str__(self) -> str:
        return "HITL_HMAC_KEY must be configured with at least 32 non-default bytes"


class ApprovalAction(BaseModel):
    action: str  # "approve" or "reject"
    operator: str


class RemediationProposalIn(BaseModel):
    incident_id: str
    command: str
    args: list[str] = Field(default_factory=list)
    description: str = ""
    risk_level: str = "low"


def _is_operator_authorized(role: str) -> bool:
    return role in config.operator_roles


def _is_command_allowlisted(command: str) -> bool:
    return any(
        command == allowed or command.startswith(f"{allowed} ")
        for allowed in config.allowlist_commands
    )


def bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def require_operator(role: str | None, authorization: str | None) -> str:
    token = bearer_token(authorization)
    token_name = f"HITL_{(role or '').upper().replace('-', '_')}_TOKEN"
    expected_token = os.environ.get(token_name)
    if (
        not role
        or not _is_operator_authorized(role)
        or not token
        or not expected_token
        or not hmac.compare_digest(token, expected_token)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Operator authentication required"
        )
    return role


def _require_agent(authorization: str | None) -> None:
    token = bearer_token(authorization)
    expected_token = os.environ.get("HITL_AGENT_TOKEN")
    if not token or not expected_token or not hmac.compare_digest(token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Agent authentication required"
        )


def _hmac_key() -> bytes:
    key = os.environ.get("HITL_HMAC_KEY", "")
    key_bytes = key.encode("utf-8")
    if len(key_bytes) < MIN_HMAC_KEY_BYTES or "changeme" in key.lower():
        raise HitlConfigurationError
    return key_bytes


def _signature_payload(record: RemediationRequest) -> str:
    return json.dumps(
        {
            "id": record.id,
            "incident_id": record.incident_id,
            "command": record.command,
            "args": record.args,
            "status": record.status.value,
            "proposed_by": record.proposed_by,
            "approved_by": record.approved_by,
            "approved_at": record.approved_at.isoformat() if record.approved_at else None,
            "created_at": record.created_at.isoformat(),
            "executed_at": record.executed_at.isoformat() if record.executed_at else None,
            "execution_result": record.execution_result,
        },
        sort_keys=True,
    )


def _sign(record: RemediationRequest) -> str:
    payload = _signature_payload(record)
    return hmac.new(_hmac_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _has_valid_signature(record: RemediationRequest) -> bool:
    return bool(record.hmac_signature) and hmac.compare_digest(
        _sign(record), record.hmac_signature or ""
    )


def create_remediation_request_record(proposal: "RemediationProposalIn") -> RemediationRequest:
    if not _is_command_allowlisted(proposal.command):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Command is not allowlisted",
        )

    req = RemediationRequest(
        id=f"rr-{secrets.token_hex(8)}",
        incident_id=proposal.incident_id,
        command=proposal.command,
        args=proposal.args,
        status=RemediationRequestStatus.PENDING_APPROVAL,
        created_at=datetime.now(UTC),
    )
    req.hmac_signature = _sign(req)
    _requests[req.id] = req
    AGENT_TRIAGE_RUNS_TOTAL.labels(status="pending_approval").inc()
    return req


@app.post("/remediation/requests", status_code=status.HTTP_201_CREATED)
async def create_remediation_request(
    proposal: RemediationProposalIn,
    authorization: str | None = Header(default=None),
) -> RemediationRequest:
    _require_agent(authorization)
    return create_remediation_request_record(proposal)


@app.get("/remediation/requests/{req_id}")
async def get_remediation_request(
    req_id: str,
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
) -> RemediationRequest:
    require_operator(x_operator_role, authorization)
    req = _requests.get(req_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    if not _has_valid_signature(req):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Remediation integrity check failed"
        )
    return req


@app.post("/remediation/requests/{req_id}/approve")
async def approve_remediation(
    req_id: str,
    action: ApprovalAction,
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
) -> RemediationRequest:
    role = require_operator(x_operator_role, authorization)
    return _update_remediation_status(req_id, action, role, "approve")


@app.post("/remediation/requests/{req_id}/reject")
async def reject_remediation(
    req_id: str,
    action: ApprovalAction,
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
) -> RemediationRequest:
    role = require_operator(x_operator_role, authorization)
    return _update_remediation_status(req_id, action, role, "reject")


def _update_remediation_status(
    req_id: str,
    action: ApprovalAction,
    operator_role: str,
    expected_action: str,
) -> RemediationRequest:
    req = _requests.get(req_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")

    if not _has_valid_signature(req):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Remediation integrity check failed"
        )

    if action.action != expected_action:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Expected action '{expected_action}', got '{action.action}'.",
        )

    if req.status != RemediationRequestStatus.PENDING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Remediation is not pending approval (status={req.status.value})",
        )

    req.approved_by = operator_role
    req.approved_at = datetime.now(UTC)
    if expected_action == "approve":
        req.status = RemediationRequestStatus.APPROVED
        AGENT_TRIAGE_RUNS_TOTAL.labels(status="approved").inc()
    else:
        req.status = RemediationRequestStatus.REJECTED
        AGENT_TRIAGE_RUNS_TOTAL.labels(status="rejected").inc()

    req.hmac_signature = _sign(req)
    _requests[req_id] = req
    return req


@app.post("/remediation/requests/{req_id}/execute")
async def execute_remediation(
    req_id: str,
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
) -> dict[str, Any]:
    require_operator(x_operator_role, authorization)
    req = _requests.get(req_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")

    if not _has_valid_signature(req):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Remediation integrity check failed"
        )

    if req.status != RemediationRequestStatus.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Remediation not approved (status={req.status.value})",
        )

    req.status = RemediationRequestStatus.EXECUTED
    req.executed_at = datetime.now(UTC)
    req.execution_result = "executed successfully (simulated)"
    req.hmac_signature = _sign(req)
    _requests[req_id] = req
    AGENT_TRIAGE_RUNS_TOTAL.labels(status="executed").inc()

    return {"status": "executed", "result": req.execution_result}


@app.get("/remediation/requests")
async def list_remediation_requests(
    status_filter: str | None = None,
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
) -> list[RemediationRequest]:
    require_operator(x_operator_role, authorization)
    results = list(_requests.values())
    if any(not _has_valid_signature(req) for req in results):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Remediation integrity check failed"
        )
    if status_filter:
        results = [r for r in results if r.status.value == status_filter]
    return results


@app.get("/config/allowlist")
async def get_allowlist(
    authorization: str | None = Header(default=None),
    x_operator_role: str | None = Header(default=None),
) -> dict[str, list[str]]:
    require_operator(x_operator_role, authorization)
    return {"allowlist": config.allowlist_commands, "operator_roles": config.operator_roles}
