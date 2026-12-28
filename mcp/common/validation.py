import re
from typing import Any

MAX_OUTPUT_SIZE = 10_000  # bytes

SQLI_PATTERNS = [
    re.compile(
        r"(\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|EXEC|EXECUTE|UNION|TRUNCATE)\b)",
        re.IGNORECASE,
    ),
    re.compile(r"(--|#|/\*|\*/)"),
    re.compile(r"(\bOR\b\s+\d+\s*=\s*\d+|\bAND\b\s+\d+\s*=\s*\d+)"),
    re.compile(r"([';]\s*(OR|AND)\s)"),
    re.compile(r";\s*\S"),
    re.compile(r"(xp_cmdshell|sp_executesql|into\s+(dump|out)file)"),
]

PROMQL_GUARD_PATTERNS = [
    re.compile(r"(label_replace|label_join)\s*\(", re.IGNORECASE),
    re.compile(r"scalar\(", re.IGNORECASE),
]

PATH_TRAVERSAL_PATTERNS = [
    re.compile(r"\.\.(/|\\|\\)"),
    re.compile(r"(/|\\|\\)\.\."),
]


def contains_sqli(text: str) -> bool:
    return any(p.search(text) for p in SQLI_PATTERNS)


def contains_path_traversal(text: str) -> bool:
    return any(p.search(text) for p in PATH_TRAVERSAL_PATTERNS)


def is_safe_promql(query: str) -> bool:
    """PromQL queries must be read-only: no label_replace/label_join/scalar."""
    return not any(p.search(query) for p in PROMQL_GUARD_PATTERNS)


def validate_read_only(sql: str) -> tuple[bool, str]:
    """Reject statements that do not start with SELECT or a read-only CTE."""
    stripped = sql.strip()
    match = re.match(r"^(SELECT|WITH)\b", stripped, re.IGNORECASE)
    if match is None:
        first_word = stripped.split()[0].upper() if stripped.split() else ""
        return False, f"Only SELECT statements are allowed, got: {first_word}"
    if contains_sqli(sql):
        return False, "SQL injection pattern detected"
    return True, ""


def validate_promql(query: str) -> tuple[bool, str]:
    if not is_safe_promql(query):
        return (
            False,
            "PromQL query contains disallowed functions (label_replace, label_join, scalar)",
        )
    return True, ""


def validate_path(path: str) -> tuple[bool, str]:
    if contains_path_traversal(path):
        return False, "Path traversal detected"
    return True, ""


def bound_output(data: Any, max_size: int = MAX_OUTPUT_SIZE) -> Any:
    """Truncate string outputs to max_size bytes."""
    if isinstance(data, str):
        encoded = data.encode("utf-8")
        if len(encoded) > max_size:
            return encoded[:max_size].decode("utf-8", errors="ignore") + "...[truncated]"
    return data
