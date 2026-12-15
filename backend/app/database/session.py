"""Synchronous SQLAlchemy engine and session management."""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
# Keep the conventional SQLAlchemy factory name used throughout the application.
SessionLocal = sessionmaker(bind=engine, autoflush=False)  # pylint: disable=invalid-name


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and close it after use."""

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
