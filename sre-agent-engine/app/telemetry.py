from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

AGENT_TRIAGE_DURATION_SECONDS = Histogram(
    "agent_triage_duration_seconds",
    "Time spent triaging an incident",
    ["status"],
)

AGENT_TOKENS_TOTAL = Counter(
    "agent_tokens_total",
    "Total LLM tokens consumed",
    ["provider"],
)

AGENT_ESTIMATED_COST_USD = Counter(
    "agent_estimated_cost_usd",
    "Estimated LLM cost in USD",
    ["provider"],
)

AGENT_TRIAGE_RUNS_TOTAL = Counter(
    "agent_triage_runs_total",
    "Total triage runs",
    ["status"],
)

AGENT_ACTIVE_ALERTS = Gauge(
    "agent_active_alerts",
    "Number of active alerts being triaged",
)


def metrics_output() -> str:
    return generate_latest().decode("utf-8")


def metrics_content_type() -> str:
    return CONTENT_TYPE_LATEST
