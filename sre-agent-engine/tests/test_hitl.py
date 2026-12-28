import pytest
from app.hitl_gateway import _requests
from app.hitl_gateway import app as hitl_app
from app.models import RemediationRequestStatus
from fastapi.testclient import TestClient

HTTP_FORBIDDEN = 403
HTTP_CREATED = 201
HTTP_OK = 200
HTTP_CONFLICT = 409

client = TestClient(hitl_app)


@pytest.fixture(autouse=True)
def configure_hitl_secrets(monkeypatch):
    monkeypatch.setenv("HITL_HMAC_KEY", "unit-test-hmac-key-" + "x" * 40)
    monkeypatch.setenv("HITL_AGENT_TOKEN", "test-agent-token")
    monkeypatch.setenv("HITL_SRE_OPERATOR_TOKEN", "test-sre-operator-token")
    monkeypatch.setenv("HITL_ADMIN_TOKEN", "test-admin-token")


def _agent_headers():
    return {"Authorization": "Bearer test-agent-token"}


def _operator_headers(role="sre-operator"):
    return {
        "Authorization": f"Bearer test-{role}-token",
        "X-Operator-Role": role,
    }


def _create_request(proposal):
    return client.post(
        "/remediation/requests",
        json=proposal,
        headers=_agent_headers(),
    )


def test_allowlist_blocks_non_allowlisted_command():
    resp = _create_request(
        {
            "incident_id": "inc-001",
            "command": "kubectl delete namespace ai-sre",
            "args": [],
            "description": "dangerous",
            "risk_level": "high",
        }
    )
    assert resp.status_code == HTTP_FORBIDDEN
    assert "not allowlisted" in resp.json()["detail"]


def test_allowlist_allows_rollback():
    resp = _create_request(
        {
            "incident_id": "inc-002",
            "command": "argocd app rollback my-app",
            "args": [],
            "description": "rollback bad deploy",
            "risk_level": "low",
        }
    )
    assert resp.status_code == HTTP_CREATED
    data = resp.json()
    assert data["status"] == "PENDING_APPROVAL"


def test_remediation_stays_pending_until_approval():
    resp = _create_request(
        {
            "incident_id": "inc-003",
            "command": "kubectl rollout restart",
            "args": ["deployment", "api-gateway"],
            "description": "restart deployment",
            "risk_level": "low",
        }
    )
    assert resp.status_code == HTTP_CREATED
    req_id = resp.json()["id"]

    get_resp = client.get(
        f"/remediation/requests/{req_id}",
        headers=_operator_headers(),
    )
    assert get_resp.json()["status"] == "PENDING_APPROVAL"


def test_approve_changes_status():
    resp = _create_request(
        {
            "incident_id": "inc-004",
            "command": "kubectl rollout restart",
            "args": ["deployment", "orders-service"],
            "description": "restart",
            "risk_level": "low",
        }
    )
    req_id = resp.json()["id"]

    approve_resp = client.post(
        f"/remediation/requests/{req_id}/approve",
        json={"action": "approve", "operator": "sre-operator"},
        headers=_operator_headers(),
    )
    assert approve_resp.status_code == HTTP_OK
    assert approve_resp.json()["status"] == "APPROVED"


def test_reject_changes_status():
    resp = _create_request(
        {
            "incident_id": "inc-005",
            "command": "kubectl rollout restart",
            "args": ["deployment", "payments-service"],
            "description": "restart",
            "risk_level": "low",
        }
    )
    req_id = resp.json()["id"]

    reject_resp = client.post(
        f"/remediation/requests/{req_id}/reject",
        json={"action": "reject", "operator": "sre-operator"},
        headers=_operator_headers(),
    )
    assert reject_resp.status_code == HTTP_OK
    assert reject_resp.json()["status"] == "REJECTED"
    get_resp = client.get(
        f"/remediation/requests/{req_id}",
        headers=_operator_headers(),
    )
    assert get_resp.status_code == HTTP_OK


def test_unauthorized_operator_blocked():
    resp = _create_request(
        {
            "incident_id": "inc-006",
            "command": "kubectl rollout restart",
            "args": [],
            "description": "restart",
            "risk_level": "low",
        }
    )
    req_id = resp.json()["id"]

    reject_resp = client.post(
        f"/remediation/requests/{req_id}/approve",
        json={"action": "approve", "operator": "random-user"},
        headers={"X-Operator-Role": "viewer"},
    )
    assert reject_resp.status_code == HTTP_FORBIDDEN


def test_role_header_without_operator_token_cannot_approve():
    create_resp = _create_request(
        {
            "incident_id": "inc-008",
            "command": "kubectl rollout restart",
            "args": ["deployment", "api-gateway"],
        }
    )
    req_id = create_resp.json()["id"]

    response = client.post(
        f"/remediation/requests/{req_id}/approve",
        json={"action": "approve", "operator": "attacker"},
        headers={"X-Operator-Role": "sre-operator"},
    )

    assert response.status_code == HTTP_FORBIDDEN


def test_remediation_list_requires_operator_authentication():
    response = client.get("/remediation/requests")

    assert response.status_code == HTTP_FORBIDDEN


def test_remediation_creation_requires_agent_authentication():
    response = client.post(
        "/remediation/requests",
        json={"incident_id": "inc-009", "command": "kubectl rollout restart"},
    )

    assert response.status_code == HTTP_FORBIDDEN


def test_tampered_remediation_cannot_be_approved():
    create_resp = _create_request(
        {
            "incident_id": "inc-010",
            "command": "kubectl rollout restart",
            "args": ["deployment", "api-gateway"],
        }
    )
    req_id = create_resp.json()["id"]
    _requests[req_id].args.append("tampered")

    response = client.post(
        f"/remediation/requests/{req_id}/approve",
        json={"action": "approve", "operator": "attacker"},
        headers=_operator_headers(),
    )

    assert response.status_code == HTTP_CONFLICT


def test_execution_requires_approval():
    resp = _create_request(
        {
            "incident_id": "inc-007",
            "command": "kubectl rollout restart",
            "args": [],
            "description": "restart",
            "risk_level": "low",
        }
    )
    req_id = resp.json()["id"]

    exec_resp = client.post(
        f"/remediation/requests/{req_id}/execute",
        headers=_operator_headers(),
    )
    assert exec_resp.status_code == HTTP_CONFLICT


def test_remediation_request_model_status():
    assert RemediationRequestStatus.PENDING_APPROVAL.value == "PENDING_APPROVAL"
    assert RemediationRequestStatus.APPROVED.value == "APPROVED"
