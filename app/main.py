from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.errors import register_error_handlers
from app.api.v1.router import api_router
from app.broker.broker import build_broker, ensure_topology
from app.config import get_settings
from app.db.session import dispose_engine
from app.logging import configure_logging, get_logger
from app.services.outbox_relay import OutboxRelay

configure_logging()
log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    broker = build_broker()
    relay = OutboxRelay(broker)

    await broker.connect()
    log.info("api.broker.connected")

    await ensure_topology(broker)
    log.info("api.broker.topology_declared")

    relay.start()
    app.state.broker = broker
    app.state.relay = relay
    try:
        yield
    finally:
        log.info("api.shutdown.start")
        await relay.stop()
        await broker.close()
        await dispose_engine()
        log.info("api.shutdown.done")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
        default_response_class=JSONResponse,
    )
    register_error_handlers(app)
    app.include_router(api_router)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
