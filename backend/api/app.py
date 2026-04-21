import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from backend.api.errors import register_error_handlers
from backend.api.v1.router import api_router
from backend.config import settings
from backend.db.session import dispose_engine
from backend.logging import configure_logging
from backend.transport.broker import get_broker

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    broker = await get_broker()
    logger.info("Broker connected")
    app.state.broker = broker
    try:
        yield
    finally:
        logger.info("Shutting down")
        await broker.close()
        await dispose_engine()
        logger.info("Shutdown complete")


def create_app() -> FastAPI:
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
