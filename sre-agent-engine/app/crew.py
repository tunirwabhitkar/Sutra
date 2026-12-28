from typing import Any, TypedDict

from fastapi import HTTPException

from app.agents import run_parallel_agents
from app.hitl_gateway import RemediationProposalIn, create_remediation_request_record
from app.models import Alert, RemediationProposal
from app.rca import rca_to_markdown, synthesize_rca

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph

    HAS_LANGGRAPH = True
except ImportError:  # pragma: no cover
    HAS_LANGGRAPH = False


class TriageState(TypedDict, total=False):
    alert: dict[str, Any]
    context: dict[str, Any]
    agent_results: list[dict[str, Any]]
    rca_markdown: str | None
    root_cause_hypothesis: dict[str, Any]
    confidence: int
    remediation_request_id: str | None
    status: str
    error: str | None


def receive_alert(state: TriageState) -> TriageState:
    state["status"] = "received"
    return state


async def run_agents(state: TriageState) -> TriageState:
    alert = state.get("alert", {})
    context = state.get("context", {})
    state["agent_results"] = await run_parallel_agents(alert, context)
    state["status"] = "agents_complete"
    return state


def synthesize(state: TriageState) -> TriageState:
    alert = state.get("alert", {})
    results = state.get("agent_results", [])
    confidence = 75 if results and all(not result.get("error") for result in results) else 40

    proposal = RemediationProposal(
        command="kubectl rollout restart",
        args=["deployment", alert.get("service", "unknown")],
        allowlisted=True,
        description="Restart the affected deployment",
        risk_level="low",
    )

    rca = synthesize_rca(
        incident_id=alert.get("fingerprint", "unknown"),
        alert=Alert(
            alertname=alert.get("alertname", "unknown"),
            severity=alert.get("severity", "warning"),
            service=alert.get("service", "unknown"),
            started_at=alert.get("started_at", ""),
            fingerprint=alert.get("fingerprint", "unknown"),
        ),
        agent_results=results,
        confidence=confidence,
        proposed_remediation=proposal,
    )

    state["rca_markdown"] = rca_to_markdown(rca)
    state["root_cause_hypothesis"] = rca.root_cause_hypothesis.model_dump()
    state["confidence"] = rca.confidence
    state["status"] = "rca_complete"
    return state


async def submit_hitl(state: TriageState) -> TriageState:
    agent_results = state.get("agent_results", [])
    if not agent_results or any(result.get("error") for result in agent_results):
        state["error"] = "Remediation withheld because one or more investigations failed"
        state["status"] = "triage_incomplete"
        return state

    alert = state.get("alert", {})
    proposal = RemediationProposalIn(
        incident_id=alert.get("fingerprint", "unknown"),
        command="kubectl rollout restart",
        args=["deployment", alert.get("service", "unknown")],
        description="Restart the affected deployment",
        risk_level="low",
    )
    try:
        request = create_remediation_request_record(proposal)
    except HTTPException as exc:
        state["error"] = f"HITL submission failed: {exc.detail}"
        state["status"] = "hitl_failed"
    else:
        state["remediation_request_id"] = request.id
        state["status"] = "submitted_for_approval"
    return state


def build_triage_graph():
    if not HAS_LANGGRAPH:
        return None

    workflow = StateGraph(TriageState)
    workflow.add_node("receive_alert", receive_alert)
    workflow.add_node("run_agents", run_agents)
    workflow.add_node("synthesize", synthesize)
    workflow.add_node("submit_hitl", submit_hitl)

    workflow.set_entry_point("receive_alert")
    workflow.add_edge("receive_alert", "run_agents")
    workflow.add_edge("run_agents", "synthesize")
    workflow.add_edge("synthesize", "submit_hitl")
    workflow.add_edge("submit_hitl", END)

    checkpointer = MemorySaver()
    return workflow.compile(checkpointer=checkpointer)


async def triage_incident(
    alert: dict[str, Any], context: dict[str, Any] | None = None
) -> dict[str, Any]:
    if context is None:
        context = {}

    graph = build_triage_graph()
    if graph is None:
        state: TriageState = {"alert": alert, "context": context}
        state = receive_alert(state)
        state = await run_agents(state)
        state = synthesize(state)
        state = await submit_hitl(state)
        return state

    result = await graph.ainvoke(
        {"alert": alert, "context": context},
        config={"configurable": {"thread_id": alert.get("fingerprint", "default")}},
    )
    return dict(result)
