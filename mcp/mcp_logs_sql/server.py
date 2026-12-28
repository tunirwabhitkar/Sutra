import os

import asyncpg
from fastapi import FastAPI

from mcp.common.redaction import redact
from mcp.common.validation import validate_read_only


class LogsSQLMCPServer:
    """Read-only MCP server for querying service_logs in Postgres."""

    def __init__(self, database_url: str):
        self.database_url = database_url
        self.read_only = True

    async def query_logs(self, sql: str, _caller_agent: str = "unknown") -> dict:
        ok, msg = validate_read_only(sql)
        if not ok:
            return {"error": msg, "read_only": self.read_only}
        try:
            conn = await asyncpg.connect(self.database_url)
            try:
                rows = await conn.fetch(sql)
                data = [dict(row) for row in rows]
                # Redact PII/secrets in all returned values
                redacted_data = []
                for row in data:
                    redacted_row = {}
                    for k, v in row.items():
                        if isinstance(v, str):
                            redacted_row[k] = redact(v)
                        else:
                            redacted_row[k] = v
                    redacted_data.append(redacted_row)
                return {"status": "success", "data": redacted_data, "read_only": self.read_only}
            finally:
                await conn.close()
        except Exception as exc:
            return {"error": str(exc), "read_only": self.read_only}

    def mutate(self, *args, **kwargs) -> dict:
        return {"error": "mutating operations are not allowed", "read_only": self.read_only}


app = FastAPI(title="MCP Logs SQL")
server = LogsSQLMCPServer(os.getenv("DATABASE_URL", ""))


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "service": "mcp_logs_sql"}


@app.post("/query")
async def query(sql: str):
    return await server.query_logs(sql)
