"""Password hashing and signed access-token helpers."""

from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

from app.core.config import settings

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128
JWT_ALGORITHM = "HS256"
_password_hash = PasswordHash.recommended()


class JWTConfigurationError(RuntimeError):
    """Raised when the application has no acceptable signing secret."""


def validate_password_length(password: str) -> None:
    """Require a passphrase of a reasonable length before hashing it."""

    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError("Password length is outside the allowed range")


def hash_password(password: str) -> str:
    """Hash a password with pwdlib's recommended Argon2id configuration."""

    validate_password_length(password)
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password and safely reject malformed legacy hashes."""

    try:
        return _password_hash.verify(password, password_hash)
    except (HashVerificationError, UnknownHashError, ValueError):
        return False


def _signing_secret() -> str:
    """Return a configured secret or fail closed for authentication use."""

    configured_secret = settings.jwt_secret_key
    if configured_secret is None:
        raise JWTConfigurationError("JWT signing secret is not configured")

    secret = configured_secret.get_secret_value()
    if (
        len(secret.encode("utf-8")) < 32
        or secret.strip().lower().startswith("replace_with_")
    ):
        raise JWTConfigurationError("JWT signing secret is not valid")
    return secret


def ensure_jwt_signing_ready() -> None:
    """Fail before authentication if the application cannot issue tokens."""

    _signing_secret()


def create_access_token(user_id: int) -> str:
    """Create a short-lived HS256 token with the user ID in its subject claim."""

    if user_id <= 0:
        raise ValueError("User ID must be positive")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.access_token_expire_minutes)
    claims = {"sub": str(user_id), "exp": expires_at}
    return jwt.encode(claims, _signing_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int:
    """Validate a bearer token and return its positive integer user subject."""

    claims = jwt.decode(
        token,
        _signing_secret(),
        algorithms=[JWT_ALGORITHM],
        options={"require": ["exp", "sub"]},
    )
    subject = claims.get("sub")
    if (
        not isinstance(subject, str)
        or len(subject) > 19
        or not subject.isascii()
        or not subject.isdigit()
    ):
        raise jwt.InvalidTokenError("Invalid token subject")

    user_id = int(subject)
    if user_id <= 0 or user_id > 2**31 - 1 or str(user_id) != subject:
        raise jwt.InvalidTokenError("Invalid token subject")
    return user_id
