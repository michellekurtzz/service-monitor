"""Response schema for service monitoring history."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ServiceCheckRead(BaseModel):
    """Fields exposed for one persisted service check."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    service_id: int
    is_available: bool
    status_code: int | None
    response_time_ms: int | None
    error_message: str | None
    checked_at: datetime
