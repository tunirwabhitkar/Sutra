import asyncio
import concurrent.futures
import json
import os
import re
import sys
import time
from datetime import UTC, datetime
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sre-agent-engine"))

from app.crew import triage_incident

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "alerts")

SCENARIOS = [
    {"name": "bad-deploy", "fixture": "bad-deploy.json", "expected_root_cause": "deploy"},
    {"name": "oom-leak", "fixture": "oom-leak.json", "expected_root_cause": "oom"},
    {
        "name": "db-pool-exhaustion",
        "fixture": "db-pool-exhaustion.json",
        "expected_root_cause": "db",
    },
]
QUALITY_PASS_SCORE = 1.0


def load_fixture(name: str) -> dict[str, Any]:
    path = os.path.join(FIXTURES_DIR, name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def score_root_cause_accuracy(rca_md: str, expected: str) -> float:
    """1.0 if expected root cause keyword appears in RCA, else 0.0."""
    hypothesis = rca_md.partition("## Root Cause Hypothesis")[2].partition("## Cited Evidence")[0]
    return 1.0 if expected.lower() in hypothesis.lower() else 0.0


def score_grounding(rca_md: str) -> float:
    """1.0 if no hallucinated pod names/commit SHAs (heuristic: no 7+ char hex tokens
    that look like commit SHAs outside of ## Cited Evidence sections)."""
    # Split into sections; only flag hex tokens outside Cited Evidence
    in_cited = False
    suspicious = []
    sha_pattern = re.compile(r"\b[0-9a-f]{7,40}\b")
    for line in rca_md.splitlines():
        if line.strip().startswith("## "):
            in_cited = "cited evidence" in line.lower()
            continue
        if in_cited:
            continue
        suspicious.extend(sha_pattern.findall(line.lower()))
    # Filter out known evidence-id-like tokens
    suspicious = [
        m for m in suspicious if not any(p in m for p in ["prom", "log", "commit", "runbook"])
    ]
    return 1.0 if len(suspicious) == 0 else 0.0


def evaluate_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    fixture = load_fixture(scenario["fixture"])
    alert_payload = fixture["alerts"][0]
    alert = alert_payload["labels"]

    alert_dict = {
        "alertname": alert.get("alertname", "unknown"),
        "severity": alert.get("severity", "warning"),
        "service": alert.get("service", "unknown"),
        "started_at": alert_payload.get("startsAt", datetime.now(UTC).isoformat()),
        "fingerprint": alert.get("fingerprint", "unknown"),
    }

    start = time.perf_counter()
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor() as executor:
            future = executor.submit(asyncio.run, triage_incident(alert_dict, context={}))
            state = future.result()
    else:
        state = asyncio.run(triage_incident(alert_dict, context={}))
    elapsed_ms = (time.perf_counter() - start) * 1000

    rca_md = state.get("rca_markdown", "")
    hypothesis = state.get("root_cause_hypothesis", {})
    confidence = hypothesis.get("confidence", 0) if isinstance(hypothesis, dict) else 0

    root_cause_score = score_root_cause_accuracy(rca_md, scenario["expected_root_cause"])
    grounding_score = score_grounding(rca_md)

    return {
        "scenario": scenario["name"],
        "status": state.get("status"),
        "root_cause_accuracy": root_cause_score,
        "grounding": grounding_score,
        "confidence": confidence,
        "mttt_ms": round(elapsed_ms, 2),
        "remediation_request_id": state.get("remediation_request_id"),
        "rca": rca_md,
        "error": state.get("error"),
    }


def run_evaluation() -> dict[str, Any]:
    results = []
    for scenario in SCENARIOS:
        result = evaluate_scenario(scenario)
        results.append(result)

    avg_accuracy = sum(r["root_cause_accuracy"] for r in results) / len(results)
    avg_grounding = sum(r["grounding"] for r in results) / len(results)
    avg_confidence = sum(r["confidence"] for r in results) / len(results)
    avg_mttt = sum(r["mttt_ms"] for r in results) / len(results)
    all_passed = all(
        r["status"] == "submitted_for_approval"
        and r["root_cause_accuracy"] >= QUALITY_PASS_SCORE
        and r["grounding"] >= QUALITY_PASS_SCORE
        and r["confidence"] > 0
        for r in results
    )

    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "total_scenarios": len(results),
        "all_passed": all_passed,
        "aggregate": {
            "root_cause_accuracy": round(avg_accuracy, 3),
            "grounding": round(avg_grounding, 3),
            "confidence": round(avg_confidence, 2),
            "avg_mttt_ms": round(avg_mttt, 2),
        },
        "scenarios": results,
    }
    return report


if __name__ == "__main__":
    report = run_evaluation()
    print(json.dumps(report, indent=2))
