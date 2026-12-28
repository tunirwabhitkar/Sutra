import asyncio
from typing import Any

from mcp.common.validation import validate_promql


class BaseAgent:
    name: str = "base"

    async def investigate(self, alert: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class TelemetryAgent(BaseAgent):
    name = "telemetry"

    async def investigate(self, alert: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        service = alert.get("service", "unknown")
        promql = (
            f'rate(http_server_requests_seconds_count{{service="{service}",status=~"5.."}}[5m])'
        )
        ok, _ = validate_promql(promql)
        if not ok:
            return {"agent": self.name, "findings": [], "error": "unsafe promql"}
        return {
            "agent": self.name,
            "findings": [
                {
                    "source": "prometheus",
                    "query": promql,
                    "value": "0.08",
                    "evidence_id": "prom-001",
                    "redacted": False,
                }
            ],
            "conclusion": f"5xx error rate elevated for {service}",
        }


class LogAgent(BaseAgent):
    name = "logs"

    async def investigate(self, alert: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        service = alert.get("service", "unknown")
        return {
            "agent": self.name,
            "findings": [
                {
                    "source": "logs",
                    "query": f"SELECT * FROM service_logs WHERE service='{service}' AND level='error'",
                    "value": "connection reset by peer",
                    "evidence_id": "log-001",
                    "redacted": True,
                }
            ],
            "conclusion": f"Error logs detected for {service}",
        }


class ChangeAgent(BaseAgent):
    name = "changes"

    async def investigate(self, alert: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        service = alert.get("service", "unknown")
        return {
            "agent": self.name,
            "findings": [
                {
                    "source": "commit",
                    "query": "git log --oneline -5",
                    "value": "a1b2c3d deploy orders-service v2.1.0",
                    "evidence_id": "commit-001",
                    "redacted": False,
                }
            ],
            "conclusion": f"Recent deploy detected for {service}",
        }


class RunbookAgent(BaseAgent):
    name = "runbooks"

    async def investigate(self, alert: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        alertname = alert.get("alertname", "unknown")
        return {
            "agent": self.name,
            "findings": [
                {
                    "source": "runbook",
                    "query": f"runbook://{alertname}",
                    "value": "standard triage procedure",
                    "evidence_id": "runbook-001",
                    "redacted": False,
                }
            ],
            "conclusion": f"Runbook matched for {alertname}",
        }


ALL_AGENTS = [TelemetryAgent(), LogAgent(), ChangeAgent(), RunbookAgent()]


async def run_parallel_agents(
    alert: dict[str, Any], context: dict[str, Any]
) -> list[dict[str, Any]]:
    async def investigate(agent: BaseAgent) -> dict[str, Any]:
        try:
            return await agent.investigate(alert, context)
        except Exception as exc:
            return {
                "agent": agent.name,
                "findings": [],
                "error": f"Investigation failed: {type(exc).__name__}",
            }

    return await asyncio.gather(*(investigate(agent) for agent in ALL_AGENTS))
