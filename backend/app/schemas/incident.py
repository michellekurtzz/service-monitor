"""Response schema for incident history."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class IncidentRead(BaseModel):
    """Fields exposed for one service incident."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    service_id: int
    title: str
    description: str | None
    status: str
    opened_at: datetime
    resolved_at: datetime | None
