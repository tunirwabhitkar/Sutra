import hashlib
import hmac
import json
import logging
import re
import time
from collections.abc import Callable
from functools import wraps
from typing import Any

from mcp.common.redaction import redact

LOGGER = logging.getLogger(__name__)
_SENSITIVE_KEY = re.compile(
    r"password|passwd|pwd|secret|api[_-]?key|token|authorization|cookie", re.I
)
MIN_HMAC_KEY_BYTES = 32


class AuditPersistenceError(RuntimeError):
    """Raised when an audit record cannot be durably persisted."""

    def __str__(self) -> str:
        return "Audit persistence is not configured"


class WeakAuditKeyError(ValueError):
    def __str__(self) -> str:
        return "Audit HMAC key must contain at least 32 bytes"


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _SENSITIVE_KEY.search(str(key)) else _redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, str):
        return redact(value)
    return value


class AuditLogger:
    def __init__(self, hmac_key: str, pool: Any | None = None):
        key = hmac_key.encode("utf-8")
        if len(key) < MIN_HMAC_KEY_BYTES or "changeme" in hmac_key.lower():
            raise WeakAuditKeyError
        self.hmac_key = key
        self.pool = pool

    def _sign(self, payload: str) -> str:
        return hmac.new(self.hmac_key, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    async def log(
        self,
        tool_name: str,
        caller_agent: str,
        sanitized_args: dict[str, Any],
        success: bool = True,
        error: str | None = None,
    ) -> None:
        if self.pool is None:
            LOGGER.error(
                "Audit persistence is not configured",
                extra={"tool_name": tool_name, "caller_agent": caller_agent},
            )
            raise AuditPersistenceError

        timestamp = time.time()
        safe_args = _redact_value(sanitized_args)
        safe_error = redact(error) if error is not None else None
        payload = json.dumps(
            {
                "tool_name": tool_name,
                "caller_agent": caller_agent,
                "sanitized_args": safe_args,
                "timestamp": timestamp,
                "success": success,
                "error": safe_error,
            },
            sort_keys=True,
        )
        signature = self._sign(payload)

        try:
            async with self.pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO mcp_audit_log
                        (tool_name, caller_agent, sanitized_args, timestamp,
                         hmac_signature, success, error)
                    VALUES ($1, $2, $3, $4, $5, $6, $7)
                    """,
                    tool_name,
                    caller_agent,
                    json.dumps(safe_args),
                    timestamp,
                    signature,
                    success,
                    safe_error,
                )
        except Exception as exc:
            LOGGER.log(
                logging.ERROR,
                "Audit record persistence failed",
                extra={
                    "tool_name": tool_name,
                    "caller_agent": caller_agent,
                    "error_type": type(exc).__name__,
                },
                exc_info=False,
            )
            raise

    def verify(self, record: dict[str, Any]) -> bool:
        payload = json.dumps(
            {
                "tool_name": record["tool_name"],
                "caller_agent": record["caller_agent"],
                "sanitized_args": record["sanitized_args"],
                "timestamp": record["timestamp"],
                "success": record.get("success", True),
                "error": record.get("error"),
            },
            sort_keys=True,
        )
        expected = self._sign(payload)
        return hmac.compare_digest(expected, record.get("hmac_signature", ""))


def audit_decorator(logger: AuditLogger) -> Callable:
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            caller_agent = kwargs.get("_caller_agent", "unknown")
            sanitized_args = {k: v for k, v in kwargs.items() if k != "_caller_agent"}
            try:
                result = await func(*args, **kwargs)
            except Exception as exc:
                await logger.log(
                    tool_name=func.__name__,
                    caller_agent=caller_agent,
                    sanitized_args=sanitized_args,
                    success=False,
                    error=str(exc),
                )
                raise
            else:
                await logger.log(
                    tool_name=func.__name__,
                    caller_agent=caller_agent,
                    sanitized_args=sanitized_args,
                    success=True,
                )
                return result

        return wrapper

    return decorator
