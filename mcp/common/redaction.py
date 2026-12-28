import re

REDACTION_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "[REDACTED_JWT]"),
    (
        re.compile(
            r"""(?i)(["']?\b(?:password|passwd|pwd)\b["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;]+)"""
        ),
        r"\1[REDACTED_PASSWORD]",
    ),
    (
        re.compile(
            r"""(?i)(["']?\b(?:secret|api[_-]?key|token|authorization|cookie)\b["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;]+)"""
        ),
        r"\1[REDACTED_SECRET]",
    ),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"), "[REDACTED_CREDIT_CARD]"),
    (re.compile(r"\b\d{3}[-]\d{2}[-]\d{4}\b"), "[REDACTED_SSN]"),
]


def redact(text: str) -> str:
    """Deterministically redact secrets and PII from text."""
    result = text
    for pattern, replacement in REDACTION_PATTERNS:
        if callable(replacement):
            result = pattern.sub(replacement, result)
        else:
            result = pattern.sub(replacement, result)
    return result


def redact_and_count(text: str) -> tuple[str, int]:
    """Redact text and return (redacted_text, number_of_redactions).

    Counts non-overlapping matches in the original text before any replacement
    is applied, so replacement tokens are never double-counted.
    """
    count = 0
    for pattern, _ in REDACTION_PATTERNS:
        count += len(pattern.findall(text))
    redacted = redact(text)
    return redacted, count
