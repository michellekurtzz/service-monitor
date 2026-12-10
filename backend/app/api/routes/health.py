"""Application and database health endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.session import get_db

router = APIRouter()


@router.get("/health")
def get_health() -> dict[str, str]:
    """Return the application process status without checking dependencies."""

    return {"status": "ok"}


@router.get("/health/db")
def get_database_health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Run a lightweight query to check database availability."""

    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        ) from None

    return {"status": "ok", "database": "ok"}
