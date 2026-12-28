import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import close_pool, get_pool
from app.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await get_pool()
    yield
    await close_pool()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Payments Service",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.service_name = os.environ.get("SERVICE_NAME", "payments-service")
    app.state.internal_secret = os.environ.get("INTERNAL_SECRET")
    app.include_router(router)
    return app


app = create_app()
