"""Configure periodic execution of the independent monitoring sweep."""

import logging

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
    JobExecutionEvent,
    JobSubmissionEvent,
)
from apscheduler.schedulers.background import BackgroundScheduler

from app.database.session import SessionLocal
from app.services.monitoring_service import run_monitoring_sweep

logger = logging.getLogger(__name__)


def create_monitoring_scheduler(interval_seconds: int) -> BackgroundScheduler:
    """Create a scheduler for the synchronous monitoring sweep.

    BackgroundScheduler uses APScheduler's thread pool, whose shutdown(wait=True)
    waits for running synchronous jobs to finish.
    """

    scheduler = BackgroundScheduler()
    scheduler.add_job(
        run_monitoring_sweep,
        trigger="interval",
        seconds=interval_seconds,
        id="monitoring_sweep",
        kwargs={"session_factory": SessionLocal},
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_listener(
        log_scheduler_event,
        EVENT_JOB_ERROR | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES,
    )
    return scheduler


def log_scheduler_event(event: JobExecutionEvent | JobSubmissionEvent) -> None:
    """Log safe scheduler failure and skipped-run details."""

    if event.code == EVENT_JOB_ERROR:
        exception_type = type(event.exception).__name__ if event.exception else "Unknown"
        logger.error(
            "Monitoring scheduler job failed: job_id=%s exception_type=%s",
            event.job_id,
            exception_type,
        )
    elif event.code == EVENT_JOB_MISSED:
        logger.warning(
            "Monitoring scheduler missed an overdue run: job_id=%s scheduled_run_time=%s",
            event.job_id,
            event.scheduled_run_time.isoformat(),
        )
    elif event.code == EVENT_JOB_MAX_INSTANCES:
        logger.warning(
            "Monitoring scheduler skipped a run because the previous run is still active: "
            "job_id=%s skipped_runs=%d",
            event.job_id,
            len(event.scheduled_run_times),
        )
