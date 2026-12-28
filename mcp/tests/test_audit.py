import asyncio
import hashlib
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from mcp.common.audit import AuditLogger


class FakeConnection:
    def __init__(self):
        self.records = []

    async def execute(self, *record):
        self.records.append(record)


class FakePool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return self

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False


class FailingConnection:
    async def execute(self, *record):
        raise AuditDatabaseUnavailableError


class AuditDatabaseUnavailableError(RuntimeError):
    def __str__(self) -> str:
        return "audit database unavailable"


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_audit_log_creates_signed_record():
    connection = FakeConnection()
    logger = AuditLogger(hmac_key="test-key-123-" + "x" * 32, pool=FakePool(connection))
    _run(
        logger.log(
            tool_name="query_logs", caller_agent="sre-agent", sanitized_args={"sql": "SELECT 1"}
        )
    )
    assert len(connection.records) == 1
    record = connection.records[0]
    hmac_signature = record[5]
    assert isinstance(hmac_signature, str)
    assert len(hmac_signature) == hashlib.sha256().digest_size * 2


def test_audit_log_failure_is_propagated():
    logger = AuditLogger(hmac_key="test-key-" + "x" * 32, pool=FakePool(FailingConnection()))

    with pytest.raises(RuntimeError, match="audit database unavailable"):
        _run(
            logger.log(
                tool_name="query_logs",
                caller_agent="sre-agent",
                sanitized_args={"sql": "SELECT 1"},
            )
        )


def test_audit_log_requires_persistence():
    logger = AuditLogger(hmac_key="test-key-" + "x" * 32)

    with pytest.raises(RuntimeError, match="persistence is not configured"):
        _run(
            logger.log(
                tool_name="query_logs",
                caller_agent="sre-agent",
                sanitized_args={"sql": "SELECT 1"},
            )
        )


def test_audit_log_redacts_sensitive_argument_values():
    connection = FakeConnection()
    logger = AuditLogger(hmac_key="test-key-redaction-" + "x" * 32, pool=FakePool(connection))
    _run(
        logger.log(
            tool_name="query_logs",
            caller_agent="sre-agent",
            sanitized_args={"password": "top-secret", "query": "token: abc123"},
        )
    )

    stored_args = json.loads(connection.records[0][3])
    assert stored_args == {
        "password": "[REDACTED]",
        "query": "token: [REDACTED_SECRET]",
    }


def test_hmac_verify_roundtrip():
    logger = AuditLogger(hmac_key="test-key-456-" + "x" * 32)
    record = {
        "tool_name": "query_logs",
        "caller_agent": "sre-agent",
        "sanitized_args": {"sql": "SELECT 1"},
        "timestamp": time.time(),
        "success": True,
        "error": None,
    }
    payload = json.dumps(record, sort_keys=True)
    sig = logger._sign(payload)
    record["hmac_signature"] = sig
    assert logger.verify(record) is True


def test_hmac_verify_detects_tampering():
    logger = AuditLogger(hmac_key="test-key-789-" + "x" * 32)
    record = {
        "tool_name": "query_logs",
        "caller_agent": "sre-agent",
        "sanitized_args": {"sql": "SELECT 1"},
        "timestamp": time.time(),
        "success": True,
        "error": None,
        "hmac_signature": "bad-signature",
    }
    assert logger.verify(record) is False


def test_audit_hmac_key_must_be_strong():
    with pytest.raises(ValueError, match="at least 32 bytes"):
        AuditLogger(hmac_key="weak")
