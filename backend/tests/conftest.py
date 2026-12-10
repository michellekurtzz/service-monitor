"""Fixtures for API tests that do not run application background jobs."""

import pytest
from fastapi import FastAPI


@pytest.fixture
def api_test_app() -> FastAPI:
    """Build an API-only app without the production lifespan scheduler."""

    from app.api.router import api_router

    application = FastAPI()
    application.include_router(api_router)
    return application
