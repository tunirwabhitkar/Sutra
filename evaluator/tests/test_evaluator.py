from evaluator.evaluator import score_grounding, score_root_cause_accuracy


def test_root_cause_score_ignores_alert_and_evidence_sections():
    rca = """# Incident RCA: db-exhaustion
## Alert
- Name: HighP99Latency
## Root Cause Hypothesis
- Hypothesis: Database pool exhausted
## Cited Evidence
- commit: a1b2c3d deployment details
"""

    assert score_root_cause_accuracy(rca, "database pool") == 1.0
    assert score_root_cause_accuracy(rca, "deployment") == 0.0


def test_grounding_accepts_hashes_only_in_cited_evidence():
    cited_hash = """# Incident RCA
## Cited Evidence
- commit: a1b2c3d
**Overall Confidence: 75%**
"""
    uncited_hash = """# Incident RCA: a1b2c3d
## Cited Evidence
- [prom-001] metric query
**Overall Confidence: 75%**
"""

    assert score_grounding(cited_hash) == 1.0
    assert score_grounding(uncited_hash) == 0.0
