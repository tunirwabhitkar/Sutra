from pydantic import BaseModel, Field


class FaultInjectionRequest(BaseModel):
    fault: str = Field(..., description="Fault type: http_500, latency, db_error")
    ms: int = Field(default=0, ge=0, le=30_000, description="Latency to inject in milliseconds")


class HealthResponse(BaseModel):
    status: str
    service: str
    database: str


class MetricsResponse(BaseModel):
    content_type: str
