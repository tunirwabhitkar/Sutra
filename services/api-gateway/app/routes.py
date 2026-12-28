import hmac

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from prometheus_client import Counter, generate_latest

from app.db import db_healthy
from app.models import FaultInjectionRequest, HealthResponse

router = APIRouter()

FAULT_INJECTION_TOTAL = Counter(
    "sre_fault_injection_total",
    "Total fault injection requests",
    ["service", "fault"],
)


@router.get("/healthz", response_model=HealthResponse, tags=["health"])
async def healthz(request: Request) -> HealthResponse:
    service = request.app.state.service_name
    db_ok = await db_healthy()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        service=service,
        database="ok" if db_ok else "unreachable",
    )


@router.get("/metrics", tags=["observability"])
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type="text/plain; version=0.0.4")


@router.post("/fault-injection", tags=["fault-injection"])
async def fault_injection(
    request: Request,
    body: FaultInjectionRequest,
    x_internal_secret: str | None = Header(default=None),
) -> dict:
    internal_secret = request.app.state.internal_secret
    if not internal_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="fault injection is not configured",
        )
    if x_internal_secret is None or not hmac.compare_digest(x_internal_secret, internal_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")

    service = request.app.state.service_name
    FAULT_INJECTION_TOTAL.labels(service=service, fault=body.fault).inc()

    if body.fault == "http_500":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="injected fault"
        )
    if body.fault == "latency":
        import asyncio

        await asyncio.sleep(body.ms / 1000.0)
        return {"status": "latency_injected", "ms": body.ms}
    if body.fault == "db_error":
        raise RuntimeError("injected database error")
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unknown fault")
