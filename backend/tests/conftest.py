"""Fixtures for API tests that do not run application background jobs."""

# Keep imports lazy so test modules can set isolated environment values first.
# pylint: disable=import-outside-toplevel

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError


@pytest.fixture
def api_test_app() -> FastAPI:
    """Build an API-only app without the production lifespan scheduler."""

    from app.api.router import api_router
    from app.main import validation_exception_handler

    application = FastAPI()
    application.add_exception_handler(RequestValidationError, validation_exception_handler)
    application.include_router(api_router)
    return application
