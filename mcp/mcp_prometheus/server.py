import os

import httpx
from fastapi import FastAPI

from mcp.common.validation import validate_promql

HTTP_ERROR_THRESHOLD = 400


class PrometheusMCPServer:
    """Read-only MCP server for Prometheus queries."""

    def __init__(self, prometheus_url: str = "http://prometheus:9090", timeout: float = 10.0):
        self.prometheus_url = prometheus_url.rstrip("/")
        self.timeout = timeout
        self.read_only = True

    async def query(self, query: str, _caller_agent: str = "unknown") -> dict:
        ok, msg = validate_promql(query)
        if not ok:
            return {"error": msg, "read_only": self.read_only}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(
                    f"{self.prometheus_url}/api/v1/query", params={"query": query}
                )
                if resp.status_code >= HTTP_ERROR_THRESHOLD:
                    return {
                        "error": f"upstream error {resp.status_code}",
                        "read_only": self.read_only,
                    }
                data = resp.json()
        except httpx.TimeoutException:
            return {"error": "upstream timeout", "read_only": self.read_only}
        except Exception as exc:
            return {"error": str(exc), "read_only": self.read_only}
        else:
            return {
                "status": data.get("status", "success"),
                "data": data.get("data", {}),
                "read_only": self.read_only,
                "query": query,
            }

    async def query_range(
        self, query: str, start: str, end: str, step: str = "15s", _caller_agent: str = "unknown"
    ) -> dict:
        ok, msg = validate_promql(query)
        if not ok:
            return {"error": msg, "read_only": self.read_only}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(
                    f"{self.prometheus_url}/api/v1/query_range",
                    params={"query": query, "start": start, "end": end, "step": step},
                )
                if resp.status_code >= HTTP_ERROR_THRESHOLD:
                    return {
                        "error": f"upstream error {resp.status_code}",
                        "read_only": self.read_only,
                    }
                data = resp.json()
        except httpx.TimeoutException:
            return {"error": "upstream timeout", "read_only": self.read_only}
        except Exception as exc:
            return {"error": str(exc), "read_only": self.read_only}
        else:
            return {
                "status": data.get("status", "success"),
                "data": data.get("data", {}),
                "read_only": self.read_only,
                "query": query,
            }

    async def alerts(self, _caller_agent: str = "unknown") -> dict:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(f"{self.prometheus_url}/api/v1/alerts")
                if resp.status_code >= HTTP_ERROR_THRESHOLD:
                    return {
                        "error": f"upstream error {resp.status_code}",
                        "read_only": self.read_only,
                    }
                data = resp.json()
        except httpx.TimeoutException:
            return {"error": "upstream timeout", "read_only": self.read_only}
        except Exception as exc:
            return {"error": str(exc), "read_only": self.read_only}
        else:
            return {
                "status": data.get("status", "success"),
                "data": data.get("data", {}),
                "read_only": self.read_only,
            }

    def mutate(self, *args, **kwargs) -> dict:
        """All mutating operations are rejected."""
        return {"error": "mutating operations are not allowed", "read_only": self.read_only}


app = FastAPI(title="MCP Prometheus")
server = PrometheusMCPServer(os.getenv("PROMETHEUS_URL", "http://prometheus:9090"))


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "service": "mcp_prometheus"}


@app.get("/query")
async def query(query: str):
    return await server.query(query)


@app.get("/query_range")
async def query_range(query: str, start: str, end: str, step: str = "15s"):
    return await server.query_range(query, start, end, step)


@app.get("/alerts")
async def alerts():
    return await server.alerts()
