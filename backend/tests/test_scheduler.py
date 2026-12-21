"""Tests for periodic monitoring configuration and application lifecycle."""

# Pytest test names describe assertions directly; helper test classes are explicit.
# pylint: disable=missing-function-docstring,missing-class-docstring

import asyncio
import logging
import os
from datetime import datetime
from threading import Event, Lock
from typing import Any
from unittest.mock import patch

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
    JobExecutionEvent,
    JobSubmissionEvent,
)
from apscheduler.schedulers.background import BackgroundScheduler
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

with patch.dict(
    os.environ,
    {
        "POSTGRES_DB": "service_monitor_test",
        "POSTGRES_USER": "service_monitor_test",
        "POSTGRES_PASSWORD": "test-only-placeholder",
    },
):
    from app.core.config import Settings, settings
    from app.core.security import JWTConfigurationError
    from app.database.session import SessionLocal
    from app.main import _shutdown_scheduler, app
    from app.services.monitoring_service import run_monitoring_sweep
    from app import main

from app.core.scheduler import create_monitoring_scheduler, log_scheduler_event


class FakeScheduler:
    """Record scheduler lifecycle calls without starting a background job."""

    def __init__(self) -> None:
        self.running = False
        self.start_calls = 0
        self.shutdown_wait_values: list[bool] = []
        self.factory_intervals: list[int] = []
        self.start_error: Exception | None = None
        self.shutdown_error: Exception | None = None

    def start(self) -> None:
        self.start_calls += 1
        self.running = True
        if self.start_error is not None:
            raise self.start_error

    def shutdown(self, *, wait: bool = True) -> None:
        self.shutdown_wait_values.append(wait)
        self.running = False
        if self.shutdown_error is not None:
            raise self.shutdown_error


@pytest.fixture
def _fake_monitoring_scheduler(monkeypatch: pytest.MonkeyPatch) -> FakeScheduler:
    """Replace only the scheduler factory used by lifecycle tests."""

    monkeypatch.setattr(
        settings,
        "jwt_secret_key",
        SecretStr("scheduler-test-secret-with-at-least-32-bytes"),
    )
    scheduler = FakeScheduler()

    def create_scheduler(interval_seconds: int) -> FakeScheduler:
        scheduler.factory_intervals.append(interval_seconds)
        return scheduler

    monkeypatch.setattr(main, "create_monitoring_scheduler", create_scheduler)
    return scheduler


def make_settings() -> Settings:
    """Build isolated settings without reading the repository's .env file."""

    return Settings(
        _env_file=None,
        postgres_db="service_monitor_test",
        postgres_user="service_monitor_test",
        postgres_password="test-only-placeholder",
    )


def test_monitoring_interval_defaults_to_sixty_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MONITORING_INTERVAL_SECONDS", raising=False)

    assert make_settings().monitoring_interval_seconds == 60


def test_monitoring_interval_can_be_overridden_by_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MONITORING_INTERVAL_SECONDS", "45")

    assert make_settings().monitoring_interval_seconds == 45


@pytest.mark.parametrize("interval", ["0", "-1"])
def test_monitoring_interval_rejects_nonpositive_values(
    monkeypatch: pytest.MonkeyPatch,
    interval: str,
) -> None:
    monkeypatch.setenv("MONITORING_INTERVAL_SECONDS", interval)

    with pytest.raises(ValidationError):
        make_settings()


def test_scheduler_registers_existing_sweep_with_configured_interval() -> None:
    scheduler = create_monitoring_scheduler(interval_seconds=37)

    jobs = scheduler.get_jobs()
    assert len(jobs) == 1
    job = jobs[0]
    assert job.func is run_monitoring_sweep
    assert job.kwargs == {"session_factory": SessionLocal}
    assert job.trigger.interval.total_seconds() == 37
    assert job.max_instances == 1
    assert job.coalesce is True


def test_scheduler_skips_overlapping_instance_of_the_same_job() -> None:
    first_job_started = Event()
    release_first_job = Event()
    first_job_finished = Event()
    overlap_skipped = Event()
    second_job_started = Event()
    invocation_lock = Lock()
    invocation_count = 0

    def blocking_job() -> None:
        nonlocal invocation_count
        with invocation_lock:
            invocation_count += 1
            current_invocation = invocation_count

        if current_invocation == 1:
            first_job_started.set()
            if release_first_job.wait(timeout=5):
                first_job_finished.set()
        else:
            second_job_started.set()

    scheduler = BackgroundScheduler()
    scheduler.add_job(
        blocking_job,
        trigger="interval",
        seconds=3600,
        id="blocking_monitoring_job",
        next_run_time=datetime.now().astimezone(),
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_listener(
        lambda event: overlap_skipped.set(),
        EVENT_JOB_MAX_INSTANCES,
    )
    scheduler.start()

    try:
        assert first_job_started.wait(timeout=5)

        # Move the next run to now and wake the scheduler to drive a controlled tick.
        scheduler.modify_job(
            "blocking_monitoring_job",
            next_run_time=datetime.now().astimezone(),
        )
        scheduler.wakeup()

        assert overlap_skipped.wait(timeout=5)
        with invocation_lock:
            assert invocation_count == 1
        assert not second_job_started.is_set()
    finally:
        release_first_job.set()
        if scheduler.running:
            scheduler.shutdown(wait=True)

    assert first_job_finished.is_set()


def test_scheduler_logs_job_errors_without_exception_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    event = JobExecutionEvent(
        EVENT_JOB_ERROR,
        "monitoring_sweep",
        "default",
        datetime.now().astimezone(),
        exception=RuntimeError("sensitive detail"),
    )

    with caplog.at_level(logging.ERROR, logger="app.core.scheduler"):
        log_scheduler_event(event)

    assert "job_id=monitoring_sweep" in caplog.text
    assert "exception_type=RuntimeError" in caplog.text
    assert "sensitive detail" not in caplog.text


def test_scheduler_logs_missed_runs_and_overlap_skips(
    caplog: pytest.LogCaptureFixture,
) -> None:
    scheduled_run_time = datetime.now().astimezone()
    missed_event = JobExecutionEvent(
        EVENT_JOB_MISSED,
        "monitoring_sweep",
        "default",
        scheduled_run_time,
    )
    overlap_event = JobSubmissionEvent(
        EVENT_JOB_MAX_INSTANCES,
        "monitoring_sweep",
        "default",
        [scheduled_run_time],
    )

    with caplog.at_level(logging.WARNING, logger="app.core.scheduler"):
        log_scheduler_event(missed_event)
        log_scheduler_event(overlap_event)

    assert "missed an overdue run" in caplog.text
    assert "skipped_runs=1" in caplog.text


def test_shutdown_waits_for_an_in_flight_synchronous_job() -> None:
    job_started = Event()
    release_job = Event()
    job_finished = Event()
    shutdown_started = Event()

    class TrackingBackgroundScheduler(BackgroundScheduler):
        def shutdown(self, *args: Any, **kwargs: Any) -> None:
            shutdown_started.set()
            super().shutdown(*args, **kwargs)

    def blocking_job() -> None:
        job_started.set()
        if release_job.wait(timeout=5):
            job_finished.set()

    scheduler = TrackingBackgroundScheduler()
    scheduler.add_job(
        blocking_job,
        trigger="date",
        run_date=datetime.now().astimezone(),
        misfire_grace_time=None,
    )
    scheduler.start()

    try:
        assert job_started.wait(timeout=5)

        async def verify_shutdown_waits() -> None:
            shutdown_task = asyncio.create_task(_shutdown_scheduler(scheduler))
            try:
                assert await asyncio.to_thread(shutdown_started.wait, 5)
                assert not shutdown_task.done()
            finally:
                release_job.set()

            await asyncio.wait_for(shutdown_task, timeout=5)

        asyncio.run(verify_shutdown_waits())
        assert job_finished.is_set()
    finally:
        release_job.set()
        if scheduler.running:
            scheduler.shutdown(wait=True)


def test_fastapi_lifespan_starts_with_valid_jwt_secret_and_shuts_down_scheduler(
    _fake_monitoring_scheduler: Any,
) -> None:
    with TestClient(app):
        assert app.state.monitoring_scheduler is _fake_monitoring_scheduler
        assert _fake_monitoring_scheduler.start_calls == 1
        assert _fake_monitoring_scheduler.factory_intervals == [
            settings.monitoring_interval_seconds
        ]
    assert _fake_monitoring_scheduler.shutdown_wait_values == [True]
    assert app.state.monitoring_scheduler is None


@pytest.mark.parametrize(
    "configured_secret",
    [
        None,
        "short",
        "replace_with_a_long_but_documented_placeholder_secret",
    ],
    ids=["missing", "too-short", "placeholder"],
)
def test_invalid_jwt_secret_prevents_startup_before_scheduler_creation(
    _fake_monitoring_scheduler: FakeScheduler,
    monkeypatch: pytest.MonkeyPatch,
    configured_secret: str | None,
) -> None:
    secret = SecretStr(configured_secret) if configured_secret is not None else None
    monkeypatch.setattr(settings, "jwt_secret_key", secret)

    with pytest.raises(JWTConfigurationError) as error:
        with TestClient(app):
            pytest.fail("Application startup should reject invalid JWT configuration")

    assert _fake_monitoring_scheduler.factory_intervals == []
    assert _fake_monitoring_scheduler.start_calls == 0
    assert _fake_monitoring_scheduler.shutdown_wait_values == []
    assert getattr(app.state, "monitoring_scheduler", None) is None
    if configured_secret is not None:
        assert configured_secret not in str(error.value)


def test_lifespan_cleans_up_scheduler_when_startup_fails(
    _fake_monitoring_scheduler: Any,
) -> None:
    _fake_monitoring_scheduler.start_error = RuntimeError("start failed")

    with pytest.raises(RuntimeError, match="start failed"):
        with TestClient(app):
            pass

    assert _fake_monitoring_scheduler.shutdown_wait_values == [True]
    assert app.state.monitoring_scheduler is None


def test_lifespan_preserves_startup_error_when_cleanup_also_fails(
    _fake_monitoring_scheduler: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _fake_monitoring_scheduler.start_error = RuntimeError("start failed")
    _fake_monitoring_scheduler.shutdown_error = RuntimeError("cleanup failed")

    with caplog.at_level(logging.ERROR, logger="app.main"):
        with pytest.raises(RuntimeError, match="start failed"):
            with TestClient(app):
                pass

    assert "cleanup after startup failure failed" in caplog.text
    assert app.state.monitoring_scheduler is None


def test_lifespan_clears_state_when_shutdown_fails(
    _fake_monitoring_scheduler: Any,
) -> None:
    _fake_monitoring_scheduler.shutdown_error = RuntimeError("shutdown failed")

    with pytest.raises(RuntimeError, match="shutdown failed"):
        with TestClient(app):
            pass

    assert app.state.monitoring_scheduler is None
