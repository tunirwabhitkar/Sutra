import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from mcp.common.redaction import redact, redact_and_count


def test_redacts_api_keys():
    assert "sk-abc123def456ghi789jkl" not in redact("key=sk-abc123def456ghi789jkl")
    assert "[REDACTED_API_KEY]" in redact("key=sk-abc123def456ghi789jkl")


def test_redacts_jwt():
    token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNt"
    result = redact(token)
    assert token not in result
    assert "[REDACTED_JWT]" in result


def test_redacts_passwords():
    result = redact("password=supersecret123")
    assert "supersecret123" not in result
    assert "[REDACTED_PASSWORD]" in result


def test_redacts_colon_separated_credentials():
    text = "password: supersecret123 token: abc123 api_key: xyz789"
    result = redact(text)

    assert "supersecret123" not in result
    assert "abc123" not in result
    assert "xyz789" not in result


def test_redacts_emails():
    result = redact("contact admin@example.com for help")
    assert "admin@example.com" not in result
    assert "[REDACTED_EMAIL]" in result


def test_redacts_credit_cards():
    result = redact("card 4111-1111-1111-1111")
    assert "4111-1111-1111-1111" not in result
    assert "[REDACTED_CREDIT_CARD]" in result


def test_redacts_all_classes_in_one_string():
    text = "sk-abc123def456ghi789jkl token=secret123 email=user@test.com card 4111111111111111"
    result = redact(text)
    assert "[REDACTED_API_KEY]" in result
    assert "[REDACTED_SECRET]" in result
    assert "[REDACTED_EMAIL]" in result
    assert "[REDACTED_CREDIT_CARD]" in result


def test_redact_and_count_returns_count():
    result, count = redact_and_count("sk-abc123def456ghi789jkl and user@test.com")
    min_redactions = 2
    assert count >= min_redactions
    assert "[REDACTED_API_KEY]" in result
    assert "[REDACTED_EMAIL]" in result


def test_no_redaction_when_no_secrets():
    assert redact("hello world, nothing secret here") == "hello world, nothing secret here"
