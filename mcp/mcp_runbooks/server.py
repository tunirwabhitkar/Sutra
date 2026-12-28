import fnmatch
import logging
import os
import re
from pathlib import Path

from fastapi import FastAPI

from mcp.common.validation import validate_path

logger = logging.getLogger(__name__)


class RunbooksMCPServer:
    """Read-only MCP server for incident runbooks."""

    def __init__(self, runbooks_dir: str = "/runbooks"):
        self.runbooks_dir = Path(runbooks_dir).resolve()
        self.read_only = True

    async def get_runbook(self, name: str, _caller_agent: str = "unknown") -> dict:
        ok, msg = validate_path(name)
        if not ok:
            return {"error": msg, "read_only": self.read_only}
        target = (self.runbooks_dir / name).resolve()
        try:
            target.relative_to(self.runbooks_dir)
        except ValueError:
            return {"error": "path traversal denied", "read_only": self.read_only}
        if not target.is_file() or not target.suffix.lower() == ".md":
            return {"error": "runbook not found", "read_only": self.read_only}
        try:
            content = target.read_text(encoding="utf-8")
        except Exception as exc:
            return {"error": str(exc), "read_only": self.read_only}
        return {
            "status": "success",
            "data": {"name": name, "content": content},
            "read_only": self.read_only,
        }

    async def search_runbooks(self, pattern: str, _caller_agent: str = "unknown") -> dict:
        if contains_path_traversal(pattern):
            return {"error": "path traversal denied", "read_only": self.read_only}
        matches = []
        try:
            for md in self.runbooks_dir.rglob("*.md"):
                try:
                    content = md.read_text(encoding="utf-8")
                except Exception as exc:
                    logger.debug("Unable to read runbook %s", md, exc_info=exc)
                    continue
                if fnmatch.fnmatch(content.lower(), f"*{pattern.lower()}*"):
                    rel = md.relative_to(self.runbooks_dir)
                    matches.append({"name": str(rel), "content": content})
        except Exception as exc:
            return {"error": str(exc), "read_only": self.read_only}
        return {"status": "success", "data": matches, "read_only": self.read_only}

    def mutate(self, *args, **kwargs) -> dict:
        return {"error": "mutating operations are not allowed", "read_only": self.read_only}


def contains_path_traversal(text: str) -> bool:
    return (
        re.search(r"\.\.(/|\\|\\)", text) is not None
        or re.search(r"(/|\\|\\)\.\.", text) is not None
    )


app = FastAPI(title="MCP Runbooks")
server = RunbooksMCPServer(os.getenv("RUNBOOKS_DIR", "/runbooks"))


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "service": "mcp_runbooks"}


@app.get("/runbooks/{name}")
async def runbook(name: str):
    return await server.get_runbook(name)


@app.get("/search")
async def search(pattern: str):
    return await server.search_runbooks(pattern)
