"""Request and response schemas for registered services."""

from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    StringConstraints,
    field_serializer,
    field_validator,
)

ServiceName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
]
SERVICE_DESCRIPTION_MAX_LENGTH = 1000
ServiceDescription = Annotated[
    str,
    StringConstraints(max_length=SERVICE_DESCRIPTION_MAX_LENGTH),
] | None


def _reject_url_credentials(value: AnyHttpUrl) -> AnyHttpUrl:
    """Reject URLs that embed an authentication username or password."""

    if value.username is not None or value.password is not None:
        raise ValueError("URL credentials are not allowed")
    return value


ServiceUrl = Annotated[AnyHttpUrl, AfterValidator(_reject_url_credentials)]


def _sanitize_legacy_url(value: str) -> str:
    """Remove URL userinfo before a stored service URL is serialized."""

    try:
        parsed_url = urlsplit(value)
    except ValueError:
        return ""

    if "@" not in parsed_url.netloc:
        return value

    safe_netloc = parsed_url.netloc.rsplit("@", maxsplit=1)[-1]
    return urlunsplit(
        (
            parsed_url.scheme,
            safe_netloc,
            parsed_url.path,
            parsed_url.query,
            parsed_url.fragment,
        )
    )


class ServiceCreate(BaseModel):
    """Fields accepted when creating a service."""

    model_config = ConfigDict(extra="forbid")

    name: ServiceName
    url: ServiceUrl
    description: ServiceDescription = None
    is_active: bool = True


class ServiceUpdate(BaseModel):
    """Fields that may be changed on an existing service."""

    model_config = ConfigDict(extra="forbid")

    name: ServiceName | None = None
    url: ServiceUrl | None = None
    description: ServiceDescription = None
    is_active: bool | None = None

    @field_validator("name", "url", "is_active")
    @classmethod
    def required_fields_cannot_be_null(cls, value: object) -> object:
        """Reject explicit nulls for fields that are non-null in the model."""

        if value is None:
            raise ValueError("This field cannot be null")
        return value


class ServiceRead(BaseModel):
    """Service fields returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @field_serializer("url")
    def sanitize_legacy_url(self, value: str) -> str:
        """Hide embedded URL credentials in serialized API responses."""

        return _sanitize_legacy_url(value)
