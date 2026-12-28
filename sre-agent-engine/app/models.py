from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AlertSeverity(StrEnum):
    WARNING = "warning"
    CRITICAL = "critical"


class Alert(BaseModel):
    alertname: str
    severity: AlertSeverity
    service: str
    namespace: str = "ai-sre"
    started_at: datetime
    fingerprint: str
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


class EvidenceItem(BaseModel):
    source: str  # promql | log | commit | runbook
    query: str
    value: Any
    redacted: bool = False
    id: str


class RootCauseHypothesis(BaseModel):
    hypothesis: str
    supported: bool
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: int = Field(ge=0, le=100)


class RemediationProposal(BaseModel):
    command: str
    args: list[str] = Field(default_factory=list)
    allowlisted: bool = False
    description: str = ""
    risk_level: str = "low"


class RCA(BaseModel):
    incident_id: str
    alert: Alert
    summary: str
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    root_cause_hypothesis: RootCauseHypothesis
    cited_evidence: list[EvidenceItem] = Field(default_factory=list)
    confidence: int = Field(ge=0, le=100)
    proposed_remediation: RemediationProposal
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RemediationRequestStatus(StrEnum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"


class RemediationRequest(BaseModel):
    id: str
    incident_id: str
    command: str
    args: list[str] = Field(default_factory=list)
    status: RemediationRequestStatus = RemediationRequestStatus.PENDING_APPROVAL
    proposed_by: str = "sre-agent-engine"
    approved_by: str | None = None
    approved_at: datetime | None = None
    hmac_signature: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    executed_at: datetime | None = None
    execution_result: str | None = None


class TriageConfig(BaseModel):
    llm_provider: str = "ollama"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "llama3.1:8b"
    llm_api_key: str = "ollama"
    llm_temperature: float = 0.1
    redaction_enabled: bool = True
    audit_enabled: bool = True
    fault_injection_enabled: bool = True
    allowlist_commands: list[str] = Field(
        default_factory=lambda: ["argocd app rollback", "kubectl rollout restart"]
    )
    operator_roles: list[str] = Field(default_factory=lambda: ["sre-operator", "admin"])
