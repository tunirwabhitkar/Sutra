# Autonomous AI SRE and Incident Triage Control Plane

A production-grade, read-only autonomous SRE system that triages incidents, correlates telemetry, and proposes remediation actions with human-in-the-loop approval.

## System Architecture

### Overview

The system is a 13-service Docker Compose stack (local) / Kubernetes deployment (cloud) that provides:

1. **Microservices** (`api-gateway`, `orders-service`, `payments-service`): FastAPI applications instrumented with Prometheus metrics and structured logging
2. **Observability Pipeline**: Prometheus → Alertmanager → Fluent Bit → Grafana
3. **Governed MCP Servers**: 4 read-only Model Context Protocol servers for Prometheus, Logs SQL, ArgoCD/Git, and Runbooks
4. **Triage Engine**: LangGraph-based autonomous incident triage with multi-agent parallel analysis
5. **HITL Approval Gateway**: Human-in-the-loop approval system with HMAC-signed audit trail
6. **Streamlit Review UI**: Web interface for reviewing and approving proposed remediation actions

### End-to-End Data Flow

```
Alert fires → Alertmanager webhook → sre-agent-engine
  → LangGraph triage workflow:
     1. Correlate alert with Prometheus metrics
     2. Query service logs via MCP Logs SQL
     3. Fetch ArgoCD sync status via MCP ArgoCD
     4. Retrieve relevant runbooks via MCP Runbooks
     5. Generate Root Cause Analysis (RCA)
     6. Propose remediation actions
  → HITL Approval Gateway → Streamlit Review UI → Human approves/rejects
  → Approved actions execute with full audit trail
```

### Service Architecture

| Service | Port | Description |
|---------|------|-------------|
| api-gateway | 8000 | Entry point, routing, auth |
| orders-service | 8000 | Order management microservice |
| payments-service | 8000 | Payment processing microservice |
| sre-agent-engine | 8000 | LangGraph triage engine + FastAPI API |
| prometheus | 9090 | Metrics collection |
| alertmanager | 9093 | Alert routing |
| grafana | 3000 | Dashboards and visualization |
| postgres | 5432 | Application database |
| fluent-bit | 2020 | Log aggregation |
| mcp-prometheus | - | Read-only Prometheus MCP |
| mcp-logs-sql | - | Read-only SQL logs MCP |
| mcp-argocd-git | - | Read-only ArgoCD/Git MCP |
| mcp-runbooks | - | Read-only Runbooks MCP |

### Observability Pipeline

```
Microservices → Prometheus (metrics) → Alertmanager (alerts) → sre-agent-engine
Microservices → stdout logs → Fluent Bit → Elasticsearch/Loki
Prometheus → Grafana (dashboards)
```

### Governed MCP Servers

All 4 MCP servers enforce:
- **Read-only governance**: Mutating operations are rejected
- **PromQL validation**: Blocks dangerous functions (label_replace, label_join, scalar)
- **SQL injection prevention**: Only SELECT/WITH statements allowed
- **Path traversal protection**: Prevents escaping configured directories
- **HMAC audit logging**: Every call is logged with HMAC-SHA256 signatures
- **PII/secret redaction**: All returned data passes through redaction filters

### LangGraph Triage Engine

The triage engine uses a state machine with the following nodes:
1. **Alert ingestion**: Validate and normalize incoming alerts
2. **Parallel agent analysis**: Run Prometheus, Logs, ArgoCD, and Runbooks agents concurrently
3. **RCA generation**: Synthesize findings into a root cause analysis
4. **Action proposal**: Generate remediation actions with risk assessment
5. **HITL gate**: Route to approval gateway for human review

### HITL Approval Gateway

- Actions are queued with HMAC-signed audit records
- Streamlit UI presents proposed actions with risk levels
- Human operators approve or reject each action
- Approved actions execute with full audit trail

## Local Quickstart

### Prerequisites

- Docker and Docker Compose
- Python 3.11+
- (Optional) kubectl for Kubernetes deployment

### Setup

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```

2. Edit `.env` with your configuration (database credentials, HMAC key, etc.)

3. Start the local stack:
   ```bash
   docker compose -f docker-compose.local.yml up -d
   ```

4. Verify the stack:
   ```bash
   docker compose -f docker-compose.local.yml ps
   curl http://localhost:8000/healthz
   ```

### Triggering Chaos Scenarios

```bash
# Set required environment variables
export PG_PASSWORD=your_password
export PG_HOST=localhost
export PG_PORT=5432
export PG_USER=postgres
export PG_DB=sre

# Run a chaos scenario
./scripts/chaos_scenarios.sh cpu-spike
./scripts/chaos_scenarios.sh memory-leak
./scripts/chaos_scenarios.sh db-pool-exhaustion
```

### Reviewing Incidents

1. Open Streamlit UI: http://localhost:8501
2. View pending incidents and proposed actions
3. Approve or reject remediation actions
4. Monitor execution status

## Security and Governance Model

### Read-Only MCP Enforcement

All MCP servers are strictly read-only:
- Mutating operations return `{"error": "mutating operations are not allowed", "read_only": true}`
- SQL queries are validated to be SELECT/WITH only
- PromQL queries are validated to exclude dangerous functions
- Path traversal is detected and blocked

### PII/Secret Redaction

All data returned by MCP servers passes through redaction filters:
- API keys (`sk-*`)
- JWT tokens
- Passwords, secrets, tokens
- Email addresses
- Credit card numbers
- SSNs

### HMAC Audit Signatures

Every MCP tool call is logged with:
- HMAC-SHA256 signature using a 32+ byte key
- Timestamp
- Caller agent identity
- Sanitized arguments
- Success/failure status

### RBAC and HITL Allowlists

- Service accounts use Kubernetes IRSA (IAM Roles for Service Accounts)
- Only allowlisted actions can be auto-executed
- All remediation actions require human approval
- Audit trail is immutable and cryptographically signed

## Cloud Deployment Guide

### Terraform (AWS EKS)

```bash
cd infra/terraform
terraform init
terraform plan -var-file=environments/dev.tfvars
terraform apply -var-file=environments/dev.tfvars
```

### Ansible (Hardening)

```bash
cd infra/ansible
ansible-playbook --syntax-check playbook_hardening.yml
ansible-playbook -i inventory playbook_hardening.yml
```

### Kubernetes (GitOps)

```bash
# Apply base manifests
kubectl apply -k k8s/base

# Apply dev overlay
kubectl apply -k k8s/overlays/dev

# Verify
kubectl get pods -n ai-sre
kubectl get svc -n ai-sre
```

## Development

### Running Tests

```bash
# Run all tests
make test

# Run specific package
python -m pytest mcp/tests -q
python -m pytest sre-agent-engine/tests -q
python -m pytest evaluator/tests -q
```

### Linting

```bash
make lint
```

### Formatting

```bash
make fmt
```

## CI/CD

The GitHub Actions workflow validates:
- Python code (ruff + black)
- All test suites
- Terraform formatting and validation
- Ansible syntax
- Kubernetes manifest validation (kubectl kustomize)
- Secret hygiene (.env never tracked)
- Docker Compose configuration
