"""FastAPI application factory and AWS Lambda entry point.

Run locally:
    uvicorn app.main:app --reload

On AWS Lambda the exported ``handler`` adapts the same ASGI app via Mangum.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.config import get_settings
from app.logging_setup import configure_logging
from app.repositories.factory import get_repository
from app.seed import seed_analysts, seed_baseline
from app.services.ml_scorer import get_scorer

logger = logging.getLogger(__name__)

API_TITLE = "AI-Powered Financial Transaction Monitoring"
API_VERSION = "1.0.0"
API_DESCRIPTION = (
    "Real-time transaction monitoring that combines a deterministic rules engine, "
    "an Isolation Forest anomaly model, and a Claude-powered Tier-2 investigator."
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Configure logging and seed baseline data on startup."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info(
        "Starting %s (storage=%s, model=%s)",
        API_TITLE,
        settings.storage_backend,
        settings.anthropic_model,
    )

    # Train the Isolation Forest now so the first scored transaction does not
    # pay the ~60ms model-fit cost inside the request path.
    get_scorer()
    logger.info("Anomaly model warmed up")

    if settings.jwt_secret_is_ephemeral:
        logger.warning(
            "JWT_SECRET not set - using a random per-process key. Sessions will "
            "not survive a restart and will not work across replicas."
        )

    if settings.seed_on_startup:
        try:
            seed_baseline(get_repository())
            seed_analysts()
        except Exception:
            logger.exception("Baseline seeding failed; continuing with an empty store")

    yield
    logger.info("Shutting down %s", API_TITLE)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    application = FastAPI(
        title=API_TITLE,
        version=API_VERSION,
        description=API_DESCRIPTION,
        lifespan=lifespan,
    )

    # The Streamlit dashboard and the Lambda Function URL are separate origins.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    application.include_router(api_router)

    @application.get("/", tags=["health"], summary="Service metadata")
    def root() -> dict[str, str]:
        """Minimal landing payload with a pointer to the docs."""
        return {"service": API_TITLE, "version": API_VERSION, "docs": "/docs"}

    return application


app = create_app()

# --- AWS Lambda adapter -----------------------------------------------------
# Imported lazily so a local run never requires mangum to be installed.
try:  # pragma: no cover - exercised only in the Lambda runtime
    from mangum import Mangum

    handler = Mangum(app, lifespan="off")
except ImportError:  # pragma: no cover
    handler = None
    logger.debug("mangum not installed - Lambda handler unavailable (local mode)")
