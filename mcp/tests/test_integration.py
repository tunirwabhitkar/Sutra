import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from mcp.mcp_argocd_git.server import ArgoCDGitMCPServer
from mcp.mcp_logs_sql.server import LogsSQLMCPServer
from mcp.mcp_prometheus.server import PrometheusMCPServer
from mcp.mcp_runbooks.server import RunbooksMCPServer

EXPECTED_ROW_COUNT = 2


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# =====================================================================
# Prometheus MCP Server Integration Tests
# =====================================================================


def test_prometheus_query_returns_mocked_data():
    server = PrometheusMCPServer(prometheus_url="http://mock-prometheus:9090")

    def handler(request):
        assert request.url.params["query"] == "up"
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"result": [{"metric": {"__name__": "up"}, "value": [1, "1"]}]},
            },
        )

    with patch("mcp.mcp_prometheus.server.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.get.return_value = httpx.Response(
            200, json={"status": "success", "data": {"result": []}}
        )
        # Use direct transport override instead
        result = _run(server.query("up"))
    assert result["status"] == "success"
    assert result["read_only"] is True


def test_prometheus_query_with_mock_transport():
    server = PrometheusMCPServer(prometheus_url="http://mock-prometheus:9090")

    def handler(request):
        assert request.url.params["query"] == "up"
        return httpx.Response(
            200, json={"status": "success", "data": {"result": [{"metric": {"__name__": "up"}}]}}
        )

    # Monkeypatch the client used by query
    class MockClient:
        def __init__(self, *args, **kwargs):
            self._client = httpx.Client(transport=httpx.MockTransport(handler))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            self._client.close()
            return False

        async def get(self, url, params=None):
            return self._client.get(url, params=params)

    with patch("mcp.mcp_prometheus.server.httpx.AsyncClient", MockClient):
        result = _run(server.query("up"))

    assert result["status"] == "success"
    assert len(result["data"]["result"]) == 1
    assert result["read_only"] is True


def test_prometheus_query_handles_timeout():
    server = PrometheusMCPServer(prometheus_url="http://mock-prometheus:9090")

    async def slow_get(*a, **k):
        await asyncio.sleep(100)

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            raise httpx.TimeoutException("timeout")

    with patch("mcp.mcp_prometheus.server.httpx.AsyncClient", MockClient):
        result = _run(server.query("up"))

    assert result["error"] == "upstream timeout"
    assert result["read_only"] is True


def test_prometheus_query_handles_upstream_error():
    server = PrometheusMCPServer(prometheus_url="http://mock-prometheus:9090")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            raise httpx.HTTPStatusError(
                "500", request=httpx.Request("GET", url), response=httpx.Response(500)
            )

    with patch("mcp.mcp_prometheus.server.httpx.AsyncClient", MockClient):
        result = _run(server.query("up"))

    assert result["error"] is not None
    assert result["read_only"] is True


def test_prometheus_query_range_returns_mocked_data():
    server = PrometheusMCPServer(prometheus_url="http://mock-prometheus:9090")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            assert params["query"] == "up"
            assert params["step"] == "30s"
            return httpx.Response(
                200, json={"status": "success", "data": {"resultType": "matrix", "result": []}}
            )

    with patch("mcp.mcp_prometheus.server.httpx.AsyncClient", MockClient):
        result = _run(
            server.query_range("up", "2024-01-01T00:00:00Z", "2024-01-01T01:00:00Z", "30s")
        )

    assert result["status"] == "success"
    assert result["read_only"] is True


def test_prometheus_alerts_returns_mocked_data():
    server = PrometheusMCPServer(prometheus_url="http://mock-prometheus:9090")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            return httpx.Response(
                200, json={"status": "success", "data": {"alerts": [{"name": "HighCPU"}]}}
            )

    with patch("mcp.mcp_prometheus.server.httpx.AsyncClient", MockClient):
        result = _run(server.alerts())

    assert result["status"] == "success"
    assert result["read_only"] is True


def test_prometheus_query_rejects_unsafe_promql():
    server = PrometheusMCPServer()
    result = _run(server.query("label_replace(up, 'foo', 'bar', 'baz', 'qux')"))
    assert "error" in result


# =====================================================================
# Logs SQL MCP Server Integration Tests
# =====================================================================


class FakeRow:
    def __init__(self, data):
        self._data = data

    def __iter__(self):
        return iter(self._data.items())

    def keys(self):
        return self._data.keys()

    def __getitem__(self, key):
        return self._data[key]


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql):
        assert sql.strip().upper().startswith("SELECT"), f"Non-SELECT SQL rejected: {sql}"
        return [FakeRow(r) for r in self.rows]

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_logs_sql_returns_redacted_rows():
    server = LogsSQLMCPServer(database_url="postgresql://user:pass@localhost/db")
    rows = [
        {
            "id": 1,
            "message": "password=sk-1234567890abcdefghi logged in",
            "service": "orders-service",
        },
        {"id": 2, "message": "user email john@example.com accessed", "service": "payments-service"},
    ]
    fake_conn = FakeConnection(rows)

    with patch("mcp.mcp_logs_sql.server.asyncpg.connect", new=AsyncMock(return_value=fake_conn)):
        result = await server.query_logs("SELECT id, message, service FROM service_logs")

    assert result["status"] == "success"
    assert len(result["data"]) == len(rows)
    assert "[REDACTED_PASSWORD]" in result["data"][0]["message"]
    assert "[REDACTED_EMAIL]" in result["data"][1]["message"]
    assert result["read_only"] is True


@pytest.mark.asyncio
async def test_logs_sql_redacts_multiple_patterns():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    rows = [
        {
            "id": 1,
            "message": "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token.sig",
        },
        {"id": 2, "message": "ssn 123-45-6789 and card 1234-5678-9012-3456"},
    ]
    fake_conn = FakeConnection(rows)

    with patch("mcp.mcp_logs_sql.server.asyncpg.connect", new=AsyncMock(return_value=fake_conn)):
        result = await server.query_logs("SELECT id, message FROM service_logs")

    assert result["status"] == "success"
    assert "[REDACTED_SECRET]" in result["data"][0]["message"]
    assert "[REDACTED_SSN]" in result["data"][1]["message"]
    assert "[REDACTED_CREDIT_CARD]" in result["data"][1]["message"]


@pytest.mark.asyncio
async def test_logs_sql_rejects_non_select():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    result = await server.query_logs("DROP TABLE service_logs")
    assert "error" in result


@pytest.mark.asyncio
async def test_logs_sql_rejects_sqli():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    result = await server.query_logs("SELECT * FROM service_logs; DROP TABLE users")
    assert "error" in result


@pytest.mark.asyncio
async def test_logs_sql_handles_connection_error():
    server = LogsSQLMCPServer(database_url="postgresql://invalid")
    with patch(
        "mcp.mcp_logs_sql.server.asyncpg.connect",
        new=AsyncMock(side_effect=Exception("connection refused")),
    ):
        result = await server.query_logs("SELECT * FROM service_logs")
    assert "error" in result
    assert result["read_only"] is True


# =====================================================================
# ArgoCD Git MCP Server Integration Tests
# =====================================================================


def test_argocd_get_app_returns_mocked_data():
    server = ArgoCDGitMCPServer(argocd_api_server="http://mock-argocd:8080", token="fake-token")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            assert headers.get("Authorization") == "Bearer fake-token"
            return httpx.Response(
                200, json={"metadata": {"name": "my-app"}, "status": {"sync": {"status": "Synced"}}}
            )

    with patch("mcp.mcp_argocd_git.server.httpx.AsyncClient", MockClient):
        result = _run(server.get_app("my-app"))

    assert result["status"] == "success"
    assert result["data"]["metadata"]["name"] == "my-app"
    assert result["read_only"] is True


def test_argocd_list_apps_returns_mocked_data():
    server = ArgoCDGitMCPServer(argocd_api_server="http://mock-argocd:8080")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            return httpx.Response(
                200,
                json={"items": [{"metadata": {"name": "app1"}}, {"metadata": {"name": "app2"}}]},
            )

    with patch("mcp.mcp_argocd_git.server.httpx.AsyncClient", MockClient):
        result = _run(server.list_apps())

    assert result["status"] == "success"
    assert len(result["data"]["items"]) == EXPECTED_ROW_COUNT


def test_argocd_handles_timeout():
    server = ArgoCDGitMCPServer(argocd_api_server="http://mock-argocd:8080")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            raise httpx.TimeoutException("timeout")

    with patch("mcp.mcp_argocd_git.server.httpx.AsyncClient", MockClient):
        result = _run(server.get_app("my-app"))

    assert result["error"] == "upstream timeout"


def test_argocd_handles_upstream_error():
    server = ArgoCDGitMCPServer(argocd_api_server="http://mock-argocd:8080")

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            raise httpx.HTTPStatusError(
                "500", request=httpx.Request("GET", url), response=httpx.Response(500)
            )

    with patch("mcp.mcp_argocd_git.server.httpx.AsyncClient", MockClient):
        result = _run(server.get_app("my-app"))

    assert result["error"] is not None


def test_argocd_rejects_path_traversal():
    server = ArgoCDGitMCPServer()
    result = _run(server.get_app("../../../etc/passwd"))
    assert "error" in result


# =====================================================================
# Runbooks MCP Server Integration Tests
# =====================================================================


def test_runbooks_get_runbook_reads_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        runbook_path = Path(tmpdir) / "incident-response.md"
        runbook_path.write_text("# Incident Response\n\nSteps to resolve.", encoding="utf-8")
        server = RunbooksMCPServer(runbooks_dir=tmpdir)

        result = _run(server.get_runbook("incident-response.md"))

    assert result["status"] == "success"
    assert "Incident Response" in result["data"]["content"]
    assert result["read_only"] is True


def test_runbooks_search_runbooks():
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "incident-response.md").write_text(
            "CPU spike mitigation steps", encoding="utf-8"
        )
        (Path(tmpdir) / "database.md").write_text("Database failover procedure", encoding="utf-8")
        server = RunbooksMCPServer(runbooks_dir=tmpdir)

        result = _run(server.search_runbooks("cpu"))

    assert result["status"] == "success"
    names = [m["name"] for m in result["data"]]
    assert "incident-response.md" in names


def test_runbooks_rejects_path_traversal():
    server = RunbooksMCPServer(runbooks_dir="/safe/dir")
    result = _run(server.get_runbook("../../../etc/passwd"))
    assert "error" in result


def test_runbooks_rejects_nonexistent_runbook():
    with tempfile.TemporaryDirectory() as tmpdir:
        server = RunbooksMCPServer(runbooks_dir=tmpdir)
        result = _run(server.get_runbook("missing.md"))
    assert "error" in result


def test_runbooks_only_reads_md_files():
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "notes.txt").write_text("not a runbook", encoding="utf-8")
        server = RunbooksMCPServer(runbooks_dir=tmpdir)
        result = _run(server.get_runbook("notes.txt"))
    assert "error" in result


def test_runbooks_escape_directory_rejected():
    """A runbook name with path traversal must not escape runbooks_dir."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create a file outside the runbooks dir
        outside = Path(tmpdir).parent / "escape.md"
        outside.write_text("escaped content", encoding="utf-8")
        try:
            server = RunbooksMCPServer(runbooks_dir=tmpdir)
            result = _run(server.get_runbook("../escape.md"))
        finally:
            outside.unlink(missing_ok=True)
    assert "error" in result


def test_runbooks_mutate_rejected():
    server = RunbooksMCPServer()
    result = server.mutate("write runbook")
    assert result["error"] is not None
    assert result["read_only"] is True
