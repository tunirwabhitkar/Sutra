import asyncio
import os
import sys
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from mcp.mcp_argocd_git.server import ArgoCDGitMCPServer
from mcp.mcp_logs_sql.server import LogsSQLMCPServer
from mcp.mcp_prometheus.server import PrometheusMCPServer
from mcp.mcp_runbooks.server import RunbooksMCPServer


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
    def __init__(self, rows=None):
        self.rows = rows or []

    async def fetch(self, sql):
        return []

    async def close(self):
        pass


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_prometheus_mutate_rejected():
    server = PrometheusMCPServer()
    result = server.mutate("DELETE FROM metrics")
    assert result["error"] is not None
    assert result["read_only"] is True


def test_logs_sql_mutate_rejected():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    result = server.mutate("DROP TABLE service_logs")
    assert result["error"] is not None
    assert result["read_only"] is True


def test_argocd_mutate_rejected():
    server = ArgoCDGitMCPServer()
    result = server.mutate("sync app")
    assert result["error"] is not None
    assert result["read_only"] is True


def test_runbooks_mutate_rejected():
    server = RunbooksMCPServer()
    result = server.mutate("write runbook")
    assert result["error"] is not None
    assert result["read_only"] is True


def test_prometheus_query_rejects_unsafe_promql():
    server = PrometheusMCPServer()
    result = _run(server.query("label_replace(up, 'foo', 'bar', 'baz', 'qux')"))
    assert "error" in result


def test_logs_sql_rejects_non_select():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    result = _run(server.query_logs("DROP TABLE service_logs"))
    assert "error" in result


def test_logs_sql_allows_read_only_select():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    with patch(
        "mcp.mcp_logs_sql.server.asyncpg.connect", new=AsyncMock(return_value=FakeConnection([]))
    ):
        result = _run(
            server.query_logs("SELECT * FROM service_logs WHERE service = 'orders-service'")
        )
    assert result["status"] == "success"


def test_logs_sql_allows_read_only_cte():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    with patch(
        "mcp.mcp_logs_sql.server.asyncpg.connect", new=AsyncMock(return_value=FakeConnection([]))
    ):
        result = _run(
            server.query_logs("WITH recent AS (SELECT * FROM service_logs) SELECT * FROM recent")
        )
    assert result["status"] == "success"


def test_logs_sql_rejects_sqli():
    server = LogsSQLMCPServer(database_url="postgresql://x")
    result = _run(server.query_logs("SELECT * FROM service_logs; DROP TABLE users"))
    assert "error" in result


def test_argocd_rejects_path_traversal():
    server = ArgoCDGitMCPServer()
    result = _run(server.get_app("../../../etc/passwd"))
    assert "error" in result


def test_all_servers_read_only_by_default():
    for srv in [
        PrometheusMCPServer(),
        LogsSQLMCPServer(database_url="postgresql://x"),
        ArgoCDGitMCPServer(),
        RunbooksMCPServer(),
    ]:
        assert srv.read_only is True
