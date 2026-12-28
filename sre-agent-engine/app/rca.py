from typing import Any

from app.models import RCA, Alert, EvidenceItem, RemediationProposal, RootCauseHypothesis


def synthesize_rca(
    incident_id: str,
    alert: Alert,
    agent_results: list[dict[str, Any]],
    confidence: int,
    proposed_remediation: RemediationProposal,
) -> RCA:
    timeline: list[dict[str, Any]] = []
    evidence: list[EvidenceItem] = []
    hypothesis_text = "No supported root cause identified."
    supported = False

    for result in agent_results:
        agent_name = result.get("agent", "unknown")
        conclusion = result.get("conclusion", "")
        timeline.append(
            {
                "agent": agent_name,
                "conclusion": conclusion or result.get("error", ""),
            }
        )
        evidence.extend(
            EvidenceItem(
                source=f.get("source", "unknown"),
                query=f.get("query", ""),
                value=f.get("value"),
                redacted=f.get("redacted", False),
                id=f.get("evidence_id", ""),
            )
            for f in result.get("findings", [])
        )
        if conclusion:
            hypothesis_text = conclusion
            supported = True

    hypothesis = RootCauseHypothesis(
        hypothesis=hypothesis_text,
        supported=supported,
        evidence_ids=[e.id for e in evidence],
        confidence=confidence,
    )

    summary = (
        f"Incident {incident_id}: {alert.severity.value} alert '{alert.alertname}' "
        f"on service {alert.service}. "
    )
    if supported:
        summary += f"Root cause: {hypothesis_text}"
    else:
        summary += "Root cause could not be determined from available evidence."

    return RCA(
        incident_id=incident_id,
        alert=alert,
        summary=summary,
        timeline=timeline,
        root_cause_hypothesis=hypothesis,
        cited_evidence=evidence,
        confidence=confidence,
        proposed_remediation=proposed_remediation,
    )


def rca_to_markdown(rca: RCA) -> str:
    lines = [
        f"# Incident RCA: {rca.incident_id}",
        "",
        "## Incident Summary",
        rca.summary,
        "",
        "## Alert",
        f"- Name: {rca.alert.alertname}",
        f"- Severity: {rca.alert.severity.value}",
        f"- Service: {rca.alert.service}",
        f"- Namespace: {rca.alert.namespace}",
        f"- Started: {rca.alert.started_at.isoformat()}",
        f"- Fingerprint: {rca.alert.fingerprint}",
        "",
        "## Timeline",
    ]
    lines.extend(f"- [{t.get('agent', 'unknown')}] {t.get('conclusion', '')}" for t in rca.timeline)
    lines.extend(
        [
            "",
            "## Root Cause Hypothesis",
            f"- Hypothesis: {rca.root_cause_hypothesis.hypothesis}",
            f"- Supported: {rca.root_cause_hypothesis.supported}",
            f"- Confidence: {rca.root_cause_hypothesis.confidence}%",
            f"- Evidence IDs: {', '.join(rca.root_cause_hypothesis.evidence_ids) or 'none'}",
            "",
            "## Cited Evidence",
        ]
    )
    for e in rca.cited_evidence:
        value = e.value
        if e.redacted:
            value = "[REDACTED]"
        lines.append(f"- [{e.id}] {e.source}: {e.query} = {value}")
    lines.extend(
        [
            "",
            f"**Overall Confidence: {rca.confidence}%**",
            "",
            "## Proposed Bounded Remediation",
            f"- Command: {rca.proposed_remediation.command}",
            f"- Args: {' '.join(rca.proposed_remediation.args)}",
            f"- Allowlisted: {rca.proposed_remediation.allowlisted}",
            f"- Risk: {rca.proposed_remediation.risk_level}",
            f"- Description: {rca.proposed_remediation.description}",
            "",
            "_Remediation requires HITL approval before execution._",
        ]
    )
    return "\n".join(lines)
