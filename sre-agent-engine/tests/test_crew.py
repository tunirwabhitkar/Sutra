import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncio

import pytest
from app.agents import run_parallel_agents
from app.crew import triage_incident

NUM_AGENTS = 4
MAX_CONFIDENCE = 100


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def configure_hitl_hmac_key(monkeypatch):
    monkeypatch.setenv("HITL_HMAC_KEY", "unit-test-hmac-key-" + "x" * 40)


def test_triage_runs_parallel_agents():
    state = _run(
        triage_incident(
            {
                "alertname": "HighErrorRate5xx",
                "severity": "critical",
                "service": "api-gateway",
                "started_at": "2026-01-01T00:00:00Z",
                "fingerprint": "fp-test-001",
            },
            context={},
        )
    )

    assert state["status"] == "submitted_for_approval"
    assert state["remediation_request_id"] is not None
    assert len(state["agent_results"]) == NUM_AGENTS
    agent_names = {r["agent"] for r in state["agent_results"]}
    assert agent_names == {"telemetry", "logs", "changes", "runbooks"}


def test_rca_contains_all_required_sections():
    state = _run(
        triage_incident(
            {
                "alertname": "PodCrashLoopBackOff",
                "severity": "critical",
                "service": "orders-service",
                "started_at": "2026-01-01T00:00:00Z",
                "fingerprint": "fp-test-002",
            },
            context={},
        )
    )

    rca_md = state["rca_markdown"]
    assert "# Incident RCA:" in rca_md
    assert "## Incident Summary" in rca_md
    assert "## Alert" in rca_md
    assert "## Timeline" in rca_md
    assert "## Root Cause Hypothesis" in rca_md
    assert "## Cited Evidence" in rca_md
    assert "## Proposed Bounded Remediation" in rca_md
    assert "Remediation requires HITL approval before execution" in rca_md


def test_rca_confidence_range():
    state = _run(
        triage_incident(
            {
                "alertname": "HighP99Latency",
                "severity": "warning",
                "service": "payments-service",
                "started_at": "2026-01-01T00:00:00Z",
                "fingerprint": "fp-test-003",
            },
            context={},
        )
    )
    # confidence is set in synthesize; verify RCA parsed from markdown has confidence
    assert "Overall Confidence:" in state["rca_markdown"]
    assert 0 <= state["root_cause_hypothesis"]["confidence"] <= MAX_CONFIDENCE


@pytest.mark.asyncio
async def test_triage_uses_async_graph_invocation(monkeypatch):
    class AsyncGraph:
        async def ainvoke(self, state, config):
            return {"status": "submitted_for_approval"}

    monkeypatch.setattr("app.crew.build_triage_graph", AsyncGraph)

    state = await triage_incident({"fingerprint": "fp-async"})

    assert state["status"] == "submitted_for_approval"


@pytest.mark.asyncio
async def test_parallel_agent_failures_are_reported(monkeypatch):
    class SuccessfulAgent:
        name = "successful"

        async def investigate(self, alert, context):
            return {"agent": self.name, "findings": []}

    class FailingAgent:
        name = "failing"

        async def investigate(self, alert, context):
            raise SensitiveBackendError

    class SensitiveBackendError(RuntimeError):
        def __str__(self):
            return "sensitive backend details"

    monkeypatch.setattr("app.agents.ALL_AGENTS", [SuccessfulAgent(), FailingAgent()])

    results = await run_parallel_agents({}, {})

    assert {result["agent"] for result in results} == {"successful", "failing"}
    failure = next(result for result in results if result["agent"] == "failing")
    assert failure["error"] == "Investigation failed: SensitiveBackendError"


@pytest.mark.asyncio
async def test_triage_withholds_remediation_when_an_agent_fails(monkeypatch):
    def use_fallback_graph():
        return None

    async def partial_agent_results(alert, context):
        return [
            {
                "agent": "telemetry",
                "findings": [],
                "error": "Investigation failed: TimeoutError",
            }
        ]

    monkeypatch.setattr("app.crew.build_triage_graph", use_fallback_graph)
    monkeypatch.setattr("app.crew.run_parallel_agents", partial_agent_results)

    state = await triage_incident(
        {
            "alertname": "HighErrorRate5xx",
            "severity": "critical",
            "service": "api-gateway",
            "started_at": "2026-01-01T00:00:00Z",
            "fingerprint": "fp-failed-agent",
        }
    )

    assert state["status"] == "triage_incomplete"
    assert state.get("remediation_request_id") is None
    assert "Investigation failed: TimeoutError" in state["rca_markdown"]
