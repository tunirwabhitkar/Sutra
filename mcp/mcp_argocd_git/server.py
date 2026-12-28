import os

import httpx
from fastapi import FastAPI

from mcp.common.validation import validate_path

HTTP_ERROR_THRESHOLD = 400


class ArgoCDGitMCPServer:
    """Read-only MCP server for ArgoCD application state."""

    def __init__(
        self,
        argocd_api_server: str = "http://argocd-server:8080",
        token: str = "",
        timeout: float = 10.0,
    ):
        self.argocd_api_server = argocd_api_server.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.read_only = True

    async def get_app(self, app_name: str, _caller_agent: str = "unknown") -> dict:
        ok, msg = validate_path(app_name)
        if not ok:
            return {"error": msg, "read_only": self.read_only}
        try:
            headers = {}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(
                    f"{self.argocd_api_server}/api/v1/applications/{app_name}",
                    headers=headers,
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
            return {"status": "success", "data": data, "read_only": self.read_only}

    async def list_apps(self, _caller_agent: str = "unknown") -> dict:
        try:
            headers = {}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(
                    f"{self.argocd_api_server}/api/v1/applications",
                    headers=headers,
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
            return {"status": "success", "data": data, "read_only": self.read_only}

    def mutate(self, *args, **kwargs) -> dict:
        return {"error": "mutating operations are not allowed", "read_only": self.read_only}


app = FastAPI(title="MCP ArgoCD Git")
server = ArgoCDGitMCPServer(
    os.getenv("ARGOCD_API_SERVER", "http://argocd-server.argocd.svc.cluster.local:8080")
)


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "service": "mcp_argocd_git"}


@app.get("/applications")
async def applications():
    return await server.list_apps()


@app.get("/applications/{app_name}")
async def application(app_name: str):
    return await server.get_app(app_name)
