# Autonomous AI SRE & Incident Triage Control Plane

An autonomous, governed incident triage control plane that receives Alertmanager webhooks, runs parallel multi-agent investigation (LangGraph), synthesizes a Markdown RCA with cited evidence, and gates remediation behind a human-in-the-loop (HITL) approval workflow with RBAC, allowlisted commands, and HMAC-signed audit.

## Architecture

See [Architecture](docs/ARCHITECTURE.md) for the system design, data flow, and deployment topology.

```mermaid
flowchart TD
    subgraph Observability
        AM[Alertmanager] -->|webhook| AE[SRE Agent Engine]
        PR[Prometheus] --> MCP_P[MCP Prometheus]
        FB[Fluent Bit] -->|service_logs| PG[Postgres]
    end

    subgraph Control Plane
        AE -->|parallel| TA[Telemetry Agent]
        AE -->|parallel| LA[Log Agent]
        AE -->|parallel| CA[Change Agent]
        AE -->|parallel| RA[Runbook Agent]
        AE --> RCA[RCA Synthesis]
        RCA --> HITL[HITL Approval Gateway]
    end

    subgraph Governed_MCP["Governed MCP Read Only"]
        HITL -->|query| MCP_P
        HITL -->|query| MCP_LS[MCP Logs SQL]
        HITL -->|query| MCP_AR[MCP ArgoCD Git]
        HITL -->|query| MCP_RB[MCP Runbooks]
        MCP_LS --> PG
    end

    subgraph Remediation_Allowlisted["Remediation Allowlisted Only"]
        HITL -->|approve/reject| OP[Operator]
        OP -->|approved| AC[ArgoCD Rollback kubectl restart]
    end

    subgraph Services
        AG[API Gateway] --> PR
        OS[Orders Service] --> PR
        PS[Payments Service] --> PR
    end

    subgraph Cloud_EKS_IRSA["Cloud EKS IRSA"]
        EKS[EKS Cluster]
        IRSA[IRSA OIDC IAM Roles]
        RDS[RDS Postgres]
    end

    AE -.->|deploy| EKS
    EKS -.->|identity| IRSA
    PG -.->|managed| RDS
```

## Repository Layout

```
ai-sre-control-plane/
├── README.md
├── docker-compose.local.yml
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── .env.example
├── .gitignore
├── Makefile
├── infra/
│   ├── terraform/          # VPC, EKS + IRSA OIDC, RDS Postgres
│   └── ansible/            # Node hardening playbook + roles
├── scripts/
│   └── chaos_scenarios.sh  # bad-deploy, oom-leak, db-pool-exhaustion
├── services/               # 3 FastAPI microservices
│   ├── api-gateway/
│   ├── orders-service/
│   └── payments-service/
├── k8s/                    # Base + dev overlays (ArgoCD/kustomize)
├── observability/          # Prometheus, Alertmanager, Fluent Bit, Grafana
├── mcp/                    # Governed read-only MCP servers + common/
│   ├── common/             # redaction, audit (HMAC), validation
│   ├── mcp_prometheus/
│   ├── mcp_logs_sql/
│   ├── mcp_argocd_git/
│   ├── mcp_runbooks/
│   └── tests/
├── sre-agent-engine/       # LangGraph triage + HITL gate + review UI
│   ├── app/
│   └── tests/
├── evaluator/              # Chaos evaluation suite + fixtures
├── .github/workflows/ci.yml
└── plans/
    └── 1797667585700-ai-sre-control-plane.md
```

## Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Cloud / IaC | AWS EKS + Terraform | IRSA (AWS-only), least-privilege pod identity |
| Multi-agent framework | LangGraph (Python) | Deterministic state, parallel branches, native HITL pause/resume |
| LLM provider | Pluggable (Ollama default / OpenAI-compatible) | $0 local chaos; flip one env var for API demo |
| Secrets/PII | Deterministic regex redaction before LLM context | Non-negotiable |
| Audit | HMAC-SHA256-signed SQL audit log | Non-negotiable integrity |
| Remediation | HITL allowlist: `argocd app rollback`, `kubectl rollout restart` | Never auto-execute |

## Local Quickstart

Prerequisites: Docker 25+, Python 3.11+, `make`.

```bash
# 1. Copy env defaults
cp .env.example .env
# Generate distinct secrets for POSTGRES_PASSWORD, GRAFANA_ADMIN_PASSWORD,
# HITL_HMAC_KEY, HITL_AGENT_TOKEN, HITL_SRE_OPERATOR_TOKEN, HITL_ADMIN_TOKEN,
# and INTERNAL_SECRET; enter them into .env.
# Example generator (run once per secret): python -c "import secrets; print(secrets.token_urlsafe(48))"
# Create the shared Alertmanager webhook token file:
# python -c "import pathlib,secrets; p=pathlib.Path('secrets/alertmanager_webhook_token'); p.parent.mkdir(exist_ok=True); p.write_text(secrets.token_urlsafe(48), encoding='utf-8')"
# DATABASE_URL in .env derives from POSTGRES_PASSWORD; keep the two values in sync.
# edit .env if needed (LLM_PROVIDER=ollama for $0 local runs)

# 2. Start the local stack
docker compose -f docker-compose.local.yml up -d --build

# 3. Verify services
curl http://localhost:8000/healthz
curl http://localhost:8001/healthz
curl http://localhost:8002/healthz

# 4. Run the evaluator (3 chaos scenarios)
python -m evaluator.evaluator

# 5. Open review UI
open http://localhost:8501

# 6. Teardown
docker compose -f docker-compose.local.yml down -v
```

Ports: API Gateway 8000, Orders 8001, Payments 8002, SRE Agent Engine 8003, Review UI 8501, Prometheus 9090, Alertmanager 9093, Grafana 3000.

## Cloud Quickstart (EKS + IRSA)

```bash
cd infra/terraform
terraform init
terraform plan -var-file=environments/dev.tfvars
terraform apply -var-file=environments/dev.tfvars
# outputs: EKS endpoint, RDS endpoint, IRSA role ARNs
# then: kubectl apply -k k8s/overlays/dev
```

Ansible node hardening:
```bash
cd infra/ansible
ansible-playbook --syntax-check playbook_hardening.yml
ansible-playbook -i inventory/hosts.yml playbook_hardening.yml
```

## Chaos Scenarios

`scripts/chaos_scenarios.sh` runs under WSL/Git Bash on Windows hosts (POSIX tools: kubectl, curl, psql).

```bash
./scripts/chaos_scenarios.sh bad-deploy
./scripts/chaos_scenarios.sh oom-leak
./scripts/chaos_scenarios.sh db-pool-exhaustion
./scripts/chaos_scenarios.sh all
```

## Evaluation

Run the automated eval across all 3 chaos scenarios:

```bash
python -m evaluator.evaluator
```

Scores: root-cause accuracy, evidence grounding (zero hallucinated pod names/commit SHAs), token usage, MTTT (mean time to triage).

## Security & Governance Guarantees

1. **Redaction before LLM context** — API keys, JWTs, passwords, emails, credit cards, SSNs are deterministically redacted (`mcp/common/redaction.py`) before any text reaches the LLM.
2. **Audit persistence** — `mcp/common/audit.py` signs persisted records and raises if persistence is unavailable. The current MCP server classes are local stubs and do not yet wire this logger into a running MCP transport.
3. **Read-only MCP by default** — All 4 MCP servers reject mutating operations (`mutate()` returns an error). Unit tests assert write operations raise (`mcp/tests/test_readonly_enforcement.py`).
4. **HITL controls** — Only allowlisted commands are proposed. Agent requests require `HITL_AGENT_TOKEN`; operator reads and state changes require a role-specific bearer token. HMAC signatures are verified before state transitions. Without configured tokens and a strong `HITL_HMAC_KEY`, requests fail closed. The Alertmanager webhook requires a bearer token from the shared, gitignored `secrets/alertmanager_webhook_token` file; active-alert reads and clearing require the admin operator token. Resolved alerts clear active state without starting triage. The current remediation store and execution are in-memory/simulated.
5. **Local credentials** — PostgreSQL and Grafana passwords have no hardcoded defaults; Compose refuses to start until strong values are configured in `.env`.
6. **SQL injection guards** — `mcp/common/validation.py` rejects non-SELECT SQL and SQLi patterns; PromQL `label_replace`/`label_join`/`scalar` are blocked; path traversal is rejected.

## Tests and lint

Run `make test` from the repository root to execute all package test suites in separate processes. The services intentionally use identical local package names (`app`), so one combined pytest process is not supported. Run `python -m ruff check .` and `python -m black --check .` for static checks.

## Sample RCA Output

```
# Incident RCA: fp-bad-deploy-001

## Incident Summary
Incident fp-bad-deploy-001: critical alert 'HighErrorRate5xx' on service api-gateway. Root cause: Recent deploy detected for api-gateway

## Alert
- Name: HighErrorRate5xx
- Severity: critical
- Service: api-gateway
- Namespace: ai-sre
- Started: 2026-01-01T00:00:00Z
- Fingerprint: fp-bad-deploy-001

## Timeline
- [telemetry] 5xx error rate elevated for api-gateway
- [logs] Error logs detected for api-gateway
- [changes] Recent deploy detected for api-gateway
- [runbooks] Runbook matched for HighErrorRate5xx

## Root Cause Hypothesis
- Hypothesis: Recent deploy detected for api-gateway
- Supported: true
- Confidence: 75%
- Evidence IDs: prom-001, log-001, commit-001, runbook-001

## Cited Evidence
- [prom-001] prometheus: rate(...) = 0.08
- [log-001] logs: SELECT ... = connection reset by peer [REDACTED]
- [commit-001] commit: git log --oneline -5 = a1b2c3d deploy orders-service v2.1.0
- [runbook-001] runbook: runbook://HighErrorRate5xx = standard triage procedure

**Overall Confidence: 75%**

## Proposed Bounded Remediation
- Command: kubectl rollout restart
- Args: deployment api-gateway
- Allowlisted: true
- Risk: low
- Description: Restart the affected deployment

_Remediation requires HITL approval before execution._
```

## Makefile Targets

- `make help` — list targets
- `make lint` — ruff + black check
- `make fmt` — ruff + black format
- `make test` — pytest
- `make infra-check` — terraform plan, ansible syntax-check, docker compose config
- `make compose-up` / `make compose-down` — local stack lifecycle

## Toolchain

- Python 3.11+, Docker, kubectl v1.36+
- Terraform and Ansible are not installed on the Windows host by default; their files are authored for validation in a Linux/CI environment.

## License

Internal use only.