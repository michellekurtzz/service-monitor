"""FastAPI application entry point."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from app.api.router import api_router
from app.core.config import settings
from app.core.scheduler import create_monitoring_scheduler
from app.core.security import ensure_jwt_signing_ready

logger = logging.getLogger(__name__)


async def validation_exception_handler(
    _request: Request,
    exception: RequestValidationError,
) -> JSONResponse:
    """Return validation errors without echoing submitted input values."""

    safe_errors = [
        {
            key: error[key]
            for key in ("loc", "msg", "type")
            if key in error
        }
        for error in exception.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(safe_errors)},
    )


async def _shutdown_scheduler(scheduler: BackgroundScheduler) -> None:
    """Wait for scheduler jobs without blocking the application's event loop."""

    if not scheduler.running:
        return

    shutdown_task = asyncio.create_task(
        asyncio.to_thread(scheduler.shutdown, wait=True)
    )
    try:
        await asyncio.shield(shutdown_task)
    except asyncio.CancelledError as cancellation:
        try:
            await shutdown_task
        # Preserve cancellation if third-party scheduler shutdown also fails.
        except Exception as error:  # pylint: disable=broad-exception-caught
            logger.error(
                "Monitoring scheduler shutdown failed during cancellation: "
                "exception_type=%s",
                type(error).__name__,
            )
        raise cancellation


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Start and stop the process-local monitoring scheduler with the API."""

    ensure_jwt_signing_ready()
    if getattr(application.state, "monitoring_scheduler", None) is not None:
        raise RuntimeError("The monitoring scheduler is already running")

    scheduler = create_monitoring_scheduler(settings.monitoring_interval_seconds)
    application.state.monitoring_scheduler = scheduler
    try:
        scheduler.start()
    # Clean up on any startup interruption, then re-raise the original exception.
    except BaseException as error:  # pylint: disable=broad-exception-caught
        try:
            await _shutdown_scheduler(scheduler)
        # Cleanup failure must not replace the original startup exception.
        except BaseException as cleanup_error:  # pylint: disable=broad-exception-caught
            logger.error(
                "Monitoring scheduler cleanup after startup failure failed: "
                "exception_type=%s",
                type(cleanup_error).__name__,
            )
        finally:
            application.state.monitoring_scheduler = None
        logger.error(
            "Monitoring scheduler startup failed: exception_type=%s",
            type(error).__name__,
        )
        raise

    try:
        yield
    finally:
        try:
            await _shutdown_scheduler(scheduler)
        except Exception as error:
            logger.error(
                "Monitoring scheduler shutdown failed: exception_type=%s",
                type(error).__name__,
            )
            raise
        finally:
            application.state.monitoring_scheduler = None


app = FastAPI(title="Service Monitor API", lifespan=lifespan)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.include_router(api_router)
