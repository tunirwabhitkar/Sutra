# Sutra

**Sutra** is a governed autonomous SRE control plane for alert triage, evidence-based root-cause analysis, and human-approved remediation.

It receives Alertmanager webhooks, coordinates parallel investigation agents, correlates Prometheus metrics and service logs, retrieves runbooks and change context, and produces a cited RCA before proposing bounded actions through a human-in-the-loop (HITL) approval gate.

## Why Sutra

- Parallel multi-agent incident investigation
- Grounded RCA with cited telemetry, logs, changes, and runbooks
- Read-only MCP integrations with validation and HMAC audit signing
- Deterministic PII and secret redaction
- Role-based HITL approval with HMAC-signed remediation requests
- Allowlisted remediation commands
- Docker Compose for local operation and Terraform/Kubernetes for AWS deployment

## Architecture

```mermaid
flowchart LR
    AM[Alertmanager] -->|Webhook| AE[SRE Agent Engine]
    AE --> TA[Telemetry Agent]
    AE --> LA[Log Agent]
    AE --> CA[Change Agent]
    AE --> RA[Runbook Agent]

    TA --> MP[MCP Prometheus]
    LA --> ML[MCP Logs SQL]
    CA --> MA[MCP ArgoCD/Git]
    RA --> MR[MCP Runbooks]

    MP --> P[Prometheus]
    ML --> PG[PostgreSQL]
    MR --> RB[Runbooks]

    AE --> RCA[RCA with cited evidence]
    RCA --> HITL[HITL approval gateway]
    HITL -->|Approved| REM[Allowlisted remediation]
```

For component boundaries, data flow, security model, and deployment details, see [Architecture](docs/ARCHITECTURE.md).

## Repository Layout

```text
services/                 FastAPI API Gateway, Orders, and Payments
sre-agent-engine/         LangGraph triage, RCA, HITL API, and Review UI
mcp/                      Governed MCP servers and shared audit/redaction code
observability/            Prometheus, Alertmanager, Fluent Bit, and Grafana
infra/terraform/          AWS VPC, EKS, IAM, and RDS
infra/ansible/            Linux and Kubernetes node hardening
k8s/                      Kubernetes base manifests and dev overlay
evaluator/                Three-scenario chaos evaluation suite
scripts/                  Chaos scenario runner
.github/workflows/ci.yml  Secret, test, lint, IaC, and security checks
```

## Local Quickstart

### Requirements

- Docker Desktop or Docker Engine with Compose v2
- Python 3.11 or newer
- A POSIX shell for the optional chaos script

### 1. Configure secrets

Create `.env` and an Alertmanager webhook secret. Replace every generated value before starting services.

```bash
cp .env.example .env

python - <<'PY'
import secrets
from pathlib import Path

env_path = Path(".env")
env = env_path.read_text(encoding="utf-8")

postgres_password = secrets.token_urlsafe(32)
values = {
    "POSTGRES_PASSWORD": postgres_password,
    "DATABASE_URL": f"postgresql+asyncpg://sre_app:{postgres_password}@postgres:5432/sre_control_plane",
    "MCP_AUDIT_HMAC_KEY": secrets.token_urlsafe(48),
    "HITL_HMAC_KEY": secrets.token_urlsafe(48),
    "HITL_AGENT_TOKEN": secrets.token_urlsafe(32),
    "HITL_SRE_OPERATOR_TOKEN": secrets.token_urlsafe(32),
    "HITL_ADMIN_TOKEN": secrets.token_urlsafe(32),
    "INTERNAL_SECRET": secrets.token_urlsafe(32),
    "GRAFANA_ADMIN_PASSWORD": secrets.token_urlsafe(32),
}

for key, value in values.items():
    prefix = f"{key}="
    lines = []
    for line in env.splitlines():
        lines.append(f"{key}={value}" if line.startswith(prefix) else line)
    env = "\n".join(lines)

env_path.write_text(env + "\n", encoding="utf-8")

secrets_dir = Path("secrets")
secrets_dir.mkdir(exist_ok=True)
(secrets_dir / "alertmanager_webhook_token").write_text(
    secrets.token_urlsafe(48),
    encoding="utf-8",
)
PY
```

### 2. Start the stack

```bash
docker compose -f docker-compose.local.yml up -d --build
docker compose -f docker-compose.local.yml ps
```

`make compose-up` is available on systems with Make installed.

### 3. Verify health and observability

```bash
curl http://localhost:8000/healthz
curl http://localhost:8001/healthz
curl http://localhost:8002/healthz
curl http://localhost:8003/healthz
curl http://localhost:9090/-/healthy
curl http://localhost:3000/api/health
curl http://localhost:9090/api/v1/targets
```

Local endpoints:

| Component | URL |
|---|---|
| API Gateway | http://localhost:8000 |
| Orders Service | http://localhost:8001 |
| Payments Service | http://localhost:8002 |
| SRE Agent Engine | http://localhost:8003 |
| HITL/Review API | http://localhost:8003/hitl |
| Review UI | http://localhost:8501 |
| Prometheus | http://localhost:9090 |
| Alertmanager | http://localhost:9093 |
| Grafana | http://localhost:3000 |

### 4. Trigger triage

Send an authenticated sample webhook from inside the stack:

```bash
docker exec sre-agent-engine python -c '
import http.client, json, pathlib

token = pathlib.Path("/run/secrets/alertmanager_webhook_token").read_text().strip()
body = json.dumps({
    "alerts": [{
        "status": "firing",
        "labels": {
            "alertname": "HighErrorRate5xx",
            "severity": "critical",
            "service": "api-gateway",
            "fingerprint": "fp-live-smoke-001",
        },
        "annotations": {"summary": "Live 5xx smoke test"},
    }]
}).encode()

client = http.client.HTTPConnection("127.0.0.1", 8003, timeout=120)
client.request(
    "POST",
    "/webhook/alert",
    body=body,
    headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
    },
)
response = client.getresponse()
print(response.status)
print(response.read().decode())
'
```

The resulting RCA can include a remediation request with `PENDING_APPROVAL` status and an HMAC signature.

### 5. Stop and clean up

```bash
docker compose -f docker-compose.local.yml down -v
rm -rf secrets
rm -f .env
```

`make compose-down` runs the volume-removing teardown on systems with Make.

## Chaos Evaluation

Run the three built-in evaluator scenarios:

```bash
python -m evaluator.evaluator
```

You can also inject local service faults:

```bash
export INTERNAL_SECRET="$(grep '^INTERNAL_SECRET=' .env | cut -d= -f2-)"
./scripts/chaos_scenarios.sh bad-deploy
./scripts/chaos_scenarios.sh oom-leak
./scripts/chaos_scenarios.sh db-pool-exhaustion
./scripts/chaos_scenarios.sh all
```

The evaluation measures root-cause accuracy, evidence grounding, confidence, and mean time to triage.

## Security and Governance

- MCP servers reject mutating operations.
- PromQL rejects unsafe functions and SQL queries allow only read-only statements.
- Paths are checked to prevent directory traversal.
- API keys, JWTs, passwords, emails, credit cards, and SSNs are redacted before LLM context.
- MCP and HITL records are HMAC-SHA256 signed.
- Agent and operator endpoints require bearer credentials and role checks.
- Remediation is limited to `argocd app rollback` and `kubectl rollout restart`.
- `.env` must never be committed. CI fails when it is tracked.

The current remediation store and execution adapter are in-memory/simulated. Production integrations should replace the execution adapter while preserving the approval and audit boundaries.

## Testing and Quality

The package-local `app` modules require isolated pytest processes:

```bash
make test
make lint
make fmt
```

Equivalent direct checks:

```bash
python -m pytest -q mcp/tests
python -m pytest -q sre-agent-engine/tests
python -m pytest -q evaluator/tests

(cd services/api-gateway && python -m pytest -q tests)
(cd services/orders-service && python -m pytest -q tests)
(cd services/payments-service && python -m pytest -q tests)

python -m ruff check .
python -m black --check .
```

CI additionally checks:

- Terraform formatting and validation
- Ansible syntax and lint
- Kubernetes Kustomize dev overlay
- Secret hygiene
- Trivy filesystem scanning

## AWS and Kubernetes

```bash
cd infra/terraform
terraform init
terraform plan -var-file=environments/dev.tfvars
terraform apply -var-file=environments/dev.tfvars

kubectl apply -k k8s/overlays/dev
```

Harden Ansible-managed nodes:

```bash
cd infra/ansible
ansible-playbook --syntax-check -i inventory/hosts.yml playbook_hardening.yml
ansible-playbook -i inventory/hosts.yml playbook_hardening.yml
```

## License

Internal use only.
