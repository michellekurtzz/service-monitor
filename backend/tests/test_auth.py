"""Authentication API and local password-reset tests using SQLite in memory."""

# Pytest injects fixtures by name; SQLAlchemy 2 sessionmaker is generic, although
# Astroid cannot infer its subscription. Descriptive test names replace docstrings.
# pylint: disable=missing-function-docstring,redefined-outer-name,unsubscriptable-object

import os
import sqlite3
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

with patch.dict(
    os.environ,
    {
        "POSTGRES_DB": "service_monitor_test",
        "POSTGRES_USER": "service_monitor_test",
        "POSTGRES_PASSWORD": "test-only-placeholder",
    },
):
    from app.core.config import Settings, settings
    from app.core.security import (
        JWTConfigurationError,
        create_access_token,
        hash_password,
        verify_password,
    )
    from app.database.base import Base
    from app.database.session import get_db
    from app.models import User
    from app.scripts import reset_user_password
    from app.services.auth_service import DuplicateEmailError, register_user

TEST_SECRET = "test-only-signing-secret-" + "x" * 48
TEST_PASSWORD = "correct horse battery staple"


def make_settings(**overrides: object) -> Settings:
    """Build settings without reading environment files or external values."""

    values: dict[str, object] = {
        "_env_file": None,
        "postgres_db": "service_monitor_test",
        "postgres_user": "service_monitor_test",
        "postgres_password": "test-only-placeholder",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def session_factory() -> Generator[sessionmaker[Session], None, None]:
    """Create a fresh isolated SQLite database for each test."""

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(
    api_test_app: FastAPI,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    """Override authentication settings and database access for API tests."""

    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))

    def override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api_test_app.dependency_overrides.clear()
    api_test_app.dependency_overrides[get_db] = override_get_db
    with TestClient(api_test_app) as test_client:
        yield test_client
    api_test_app.dependency_overrides.clear()


def add_user(
    session_factory: sessionmaker[Session],
    *,
    email: str = "user@example.test",
    password_hash: str | None = None,
) -> int:
    """Create an account in the isolated database and return its ID."""

    with session_factory() as db:
        user = User(
            name="Test user",
            email=email,
            password_hash=password_hash or hash_password(TEST_PASSWORD),
        )
        db.add(user)
        db.commit()
        return user.id


def test_password_hashing_uses_argon2id_and_verifies_only_matching_password() -> None:
    password_hash = hash_password(TEST_PASSWORD)

    assert password_hash != TEST_PASSWORD
    assert password_hash.startswith("$argon2id$")
    assert verify_password(TEST_PASSWORD, password_hash)
    assert not verify_password("incorrect password", password_hash)


def test_registration_normalizes_email_hashes_password_and_returns_public_user(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    response = client.post(
        "/auth/register",
        json={
            "name": " Example User ",
            "email": "  USER@Example.Test ",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 201
    result = response.json()
    assert set(result) == {"id", "name", "email", "created_at"}
    assert result["name"] == "Example User"
    assert result["email"] == "user@example.test"
    assert TEST_PASSWORD not in response.text
    with session_factory() as db:
        user = db.get(User, result["id"])
        assert user is not None
        assert verify_password(TEST_PASSWORD, user.password_hash)
        assert user.password_hash != TEST_PASSWORD


def test_registration_rejects_case_insensitive_duplicate_email(
    client: TestClient,
) -> None:
    first = client.post(
        "/auth/register",
        json={"name": "First", "email": "user@example.test", "password": TEST_PASSWORD},
    )
    duplicate = client.post(
        "/auth/register",
        json={"name": "Second", "email": " USER@EXAMPLE.TEST ", "password": TEST_PASSWORD},
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "An account with this email already exists"}


def test_registration_handles_email_unique_constraint_race_without_details() -> None:
    db = Mock(spec=Session)
    db.scalar.return_value = None
    db.flush.side_effect = IntegrityError(
        "insert",
        {},
        Exception("UNIQUE constraint failed: users.email"),
    )

    with pytest.raises(DuplicateEmailError):
        register_user(
            db,
            name="Example",
            email="user@example.test",
            password=TEST_PASSWORD,
        )

    db.rollback.assert_called_once()


def test_registration_commit_unique_violation_returns_generic_409(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_error = IntegrityError(
        "insert",
        {},
        sqlite3.IntegrityError(
            "UNIQUE constraint failed: users.email; private database detail"
        ),
    )

    def fail_commit(_session: Session) -> None:
        raise database_error

    monkeypatch.setattr(Session, "commit", fail_commit)
    response = client.post(
        "/auth/register",
        json={
            "name": "Example",
            "email": "race@example.test",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "An account with this email already exists"}
    assert "private database detail" not in response.text
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0


def test_registration_rejects_extra_identity_fields_without_echoing_hash(
    client: TestClient,
) -> None:
    submitted_hash = "private-password-hash-value"
    response = client.post(
        "/auth/register",
        json={
            "name": "Example",
            "email": "user@example.test",
            "password": TEST_PASSWORD,
            "user_id": 42,
            "password_hash": submitted_hash,
        },
    )

    assert response.status_code == 422
    assert submitted_hash not in response.text
    assert TEST_PASSWORD not in response.text


def test_invalid_password_length_is_rejected_without_echoing_password(
    client: TestClient,
) -> None:
    password = "too-short"
    response = client.post(
        "/auth/register",
        json={"name": "Example", "email": "user@example.test", "password": password},
    )

    assert response.status_code == 422
    assert password not in response.text
    error = response.json()["detail"][0]
    assert set(error) == {"loc", "msg", "type"}
    assert error["loc"] == ["body", "password"]


def test_malformed_json_does_not_echo_password_from_raw_body(client: TestClient) -> None:
    password_sentinel = "malformed-password-sentinel"
    request_body = (
        '{"name":"Example","email":"user@example.test",'
        f'"password":"{password_sentinel}",'
    )

    response = client.post(
        "/auth/register",
        content=request_body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert password_sentinel not in response.text
    assert set(response.json()["detail"][0]) == {"loc", "msg", "type"}


def test_registration_rejects_invalid_email(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"name": "Example", "email": "not-an-email", "password": TEST_PASSWORD},
    )

    assert response.status_code == 422


def test_login_returns_bearer_token_with_user_subject_and_expiry(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    user_id = add_user(session_factory, email="User@Example.Test")

    response = client.post(
        "/auth/login",
        json={"email": " user@example.test ", "password": TEST_PASSWORD},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["token_type"] == "bearer"
    assert result["expires_in"] == 20 * 60
    assert result["user"]["id"] == user_id
    assert set(result["user"]) == {"id", "name", "email", "created_at"}
    claims = jwt.decode(
        result["access_token"],
        TEST_SECRET,
        algorithms=["HS256"],
    )
    assert claims["sub"] == str(user_id)
    assert set(claims) == {"sub", "exp"}


def test_login_uses_same_generic_401_for_unknown_user_and_wrong_password(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    add_user(session_factory)
    wrong_password = client.post(
        "/auth/login",
        json={"email": "user@example.test", "password": "incorrect"},
    )
    unknown_email = client.post(
        "/auth/login",
        json={"email": "missing@example.test", "password": "incorrect"},
    )

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {
        "detail": "Invalid email or password"
    }
    assert wrong_password.headers["www-authenticate"] == "Bearer"


def test_login_safely_rejects_invalid_legacy_password_hash(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    add_user(session_factory, password_hash="legacy-invalid-value")

    response = client.post(
        "/auth/login",
        json={"email": "user@example.test", "password": TEST_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


def test_login_rejects_multiple_case_insensitive_email_matches(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    add_user(session_factory, email="duplicate@example.test")
    add_user(session_factory, email="DUPLICATE@example.test")

    response = client.post(
        "/auth/login",
        json={"email": "duplicate@example.test", "password": TEST_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


def test_access_token_expiration_defaults_to_twenty_minutes() -> None:
    assert make_settings().access_token_expire_minutes == 20


@pytest.mark.parametrize("expiration", [1, 1440])
def test_access_token_expiration_accepts_configured_boundaries(
    expiration: int,
) -> None:
    configured = make_settings(access_token_expire_minutes=expiration)
    assert configured.access_token_expire_minutes == expiration


def test_access_token_expiration_rejects_value_over_twenty_four_hours() -> None:
    with pytest.raises(ValidationError):
        make_settings(access_token_expire_minutes=1441)


def test_current_user_endpoint_returns_public_profile_only(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    add_user(session_factory)
    token = client.post(
        "/auth/login",
        json={"email": "user@example.test", "password": TEST_PASSWORD},
    ).json()["access_token"]

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert set(response.json()) == {"id", "name", "email", "created_at"}
    assert "password_hash" not in response.json()
    assert TEST_PASSWORD not in response.text


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        jwt.encode(
            {"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(minutes=1)},
            "different-test-secret-with-32-bytes-minimum",
            algorithm="HS256",
        ),
        jwt.encode(
            {"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(minutes=1)},
            TEST_SECRET,
            algorithm="HS512",
        ),
        jwt.encode(
            {"sub": "not-a-user-id", "exp": datetime.now(timezone.utc) + timedelta(minutes=1)},
            TEST_SECRET,
            algorithm="HS256",
        ),
        jwt.encode(
            {"sub": "1", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
            TEST_SECRET,
            algorithm="HS256",
        ),
    ],
    ids=["malformed", "wrong-signature", "wrong-algorithm", "invalid-subject", "expired"],
)
def test_current_user_rejects_invalid_tokens(client: TestClient, token: str) -> None:
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}
    assert response.headers["www-authenticate"] == "Bearer"


def test_current_user_rejects_missing_bearer_token(client: TestClient) -> None:
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_current_user_rejects_token_for_deleted_user(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    user_id = add_user(session_factory)
    token = create_access_token(user_id)
    with session_factory() as db:
        db.delete(db.get(User, user_id))
        db.commit()

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_authentication_fails_closed_without_a_valid_signing_secret(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "jwt_secret_key", None)

    login_response = client.post(
        "/auth/login",
        json={"email": "missing@example.test", "password": "incorrect"},
    )
    token = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(minutes=1)},
        TEST_SECRET,
        algorithm="HS256",
    )
    me_response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert login_response.status_code == 503
    assert me_response.status_code == 503
    with pytest.raises(JWTConfigurationError):
        create_access_token(1)


def test_local_password_reset_prompts_without_echoing_and_updates_only_hash(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user_id = add_user(
        session_factory,
        email="Owner@Example.Test",
        password_hash="old-invalid-hash",
    )
    original_count = _user_count(session_factory)
    new_password = "new secure local passphrase"
    prompts = iter([new_password, new_password])
    monkeypatch.setattr(reset_user_password, "SessionLocal", session_factory)
    monkeypatch.setattr("builtins.input", lambda _prompt: " owner@example.test ")
    monkeypatch.setattr(reset_user_password, "getpass", lambda _prompt: next(prompts))

    reset_user_password.main()

    output = capsys.readouterr().out
    assert "Password reset completed." in output
    assert new_password not in output
    with session_factory() as db:
        user = db.get(User, user_id)
        assert user is not None
        assert user.name == "Test user"
        assert user.email == "Owner@Example.Test"
        assert verify_password(new_password, user.password_hash)
        assert user.password_hash != "old-invalid-hash"
    assert _user_count(session_factory) == original_count


def test_local_password_reset_rejects_mismatched_confirmation_without_changes(
    session_factory: sessionmaker[Session],
) -> None:
    user_id = add_user(session_factory, password_hash="old-invalid-hash")

    with session_factory() as db, pytest.raises(reset_user_password.PasswordResetError):
        reset_user_password.reset_existing_user_password(
            db,
            email="user@example.test",
            password="new secure local passphrase",
            confirmation="different secure passphrase",
        )

    with session_factory() as db:
        user = db.get(User, user_id)
        assert user is not None
        assert user.password_hash == "old-invalid-hash"


def test_local_password_reset_rejects_ambiguous_case_insensitive_matches(
    session_factory: sessionmaker[Session],
) -> None:
    add_user(session_factory, email="owner@example.test", password_hash="first-hash")
    add_user(session_factory, email="OWNER@example.test", password_hash="second-hash")

    with session_factory() as db, pytest.raises(reset_user_password.PasswordResetError):
        reset_user_password.reset_existing_user_password(
            db,
            email="owner@example.test",
            password="new secure local passphrase",
            confirmation="new secure local passphrase",
        )

    with session_factory() as db:
        hashes = list(db.scalars(select(User.password_hash).order_by(User.id)))
    assert hashes == ["first-hash", "second-hash"]


def test_local_password_reset_does_not_create_a_missing_account(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db, pytest.raises(reset_user_password.PasswordResetError):
        reset_user_password.reset_existing_user_password(
            db,
            email="missing@example.test",
            password="new secure local passphrase",
            confirmation="new secure local passphrase",
        )

    assert _user_count(session_factory) == 0


def _user_count(session_factory: sessionmaker[Session]) -> int:
    """Return the account count for a focused assertion in reset tests."""

    with session_factory() as db:
        return int(db.scalar(select(func.count()).select_from(User)) or 0)
