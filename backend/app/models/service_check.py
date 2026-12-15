"""Model for one availability check result."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from .service import Service


class ServiceCheck(Base):  # pylint: disable=too-few-public-methods
    """The recorded outcome and timing of a service availability check."""

    __tablename__ = "service_checks"
    __table_args__ = (
        CheckConstraint(
            "status_code >= 100 AND status_code <= 599",
            name="ck_service_checks_status_code_range",
        ),
        CheckConstraint(
            "response_time_ms >= 0",
            name="ck_service_checks_response_time_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True, nullable=False)
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
    )
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    response_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    service: Mapped[Service] = relationship(back_populates="checks")


Index(
    "ix_service_checks_service_checked_at",
    ServiceCheck.service_id,
    ServiceCheck.checked_at.desc(),
)
