import logging
import os

from celery import Celery

import smtplib

from app.database import SessionLocal
from app.models import Task, User, ProjectMember

from app.services.email_service import (
    send_task_assignment_email,
)

# Load environment variables before configuring Celery.
from app.core import config


logger = logging.getLogger(__name__)


CELERY_BROKER_URL = os.getenv(
    "CELERY_BROKER_URL",
    "redis://localhost:6379/0",
)

CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND",
    "redis://localhost:6379/1",
)


celery_app = Celery(
    "sprintpulse",
    broker=CELERY_BROKER_URL,
    backend=CELERY_RESULT_BACKEND,
)


celery_app.conf.update(
    # Only accept JSON-serialized messages.
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],

    # Use consistent timestamps.
    timezone="UTC",
    enable_utc=True,

    # Retry broker connections during worker startup.
    broker_connection_retry_on_startup=True,

    # Avoid indefinite broker connection attempts.
    broker_connection_timeout=3,

    # Keep API-side publishing retries bounded.
    task_publish_retry=True,
    task_publish_retry_policy={
        "max_retries": 1,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 0.2,
    },

    # Track running tasks.
    task_track_started=True,

    # Automatically expire stored results after one hour.
    result_expires=3600,

    # Avoid reserving excessive jobs per worker process.
    worker_prefetch_multiplier=1,
)


@celery_app.task(
    name="app.core.worker.send_welcome_notification"
)
def send_welcome_notification(user_id: str) -> dict:
    """
    Process a welcome notification in the background.

    This sample task simulates notification delivery
    without contacting an external email provider.
    """

    logger.info(
        "Processing welcome notification for user_id=%s",
        user_id,
    )

    # Future integration:
    # Fetch the user and send an email or notification.

    logger.info(
        "Welcome notification processed for user_id=%s",
        user_id,
    )

    return {
        "user_id": user_id,
        "status": "success",
        "message": "Welcome notification processed",
    }


@celery_app.task(
    bind=True,
    name="app.core.worker.dispatch_task_assignment_email",
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    autoretry_for=(
        smtplib.SMTPServerDisconnected,
        TimeoutError,
        ConnectionError,
    ),
    ignore_result=True,
)
def dispatch_task_assignment_email(
    self,
    task_id: str,
    assignee_id: str,
    assigner_id: str,
) -> dict:
    """Send a task assignment email in a background worker."""

    with SessionLocal() as db:

        task = db.get(Task, task_id)
        assignee = db.get(User, assignee_id)
        assigner = db.get(User, assigner_id)

        if not task or not assignee or not assigner:
            logger.warning(
                "Skipping assignment email: missing records, task_id=%s",
                task_id,
            )

            return {"status": "skipped"}

        if task.deleted_at is not None:
            return {"status": "skipped"}

        # Avoid sending outdated assignment notifications.
        if task.assignee_id != assignee_id:
            logger.info(
                "Skipping outdated assignment email: task_id=%s",
                task_id,
            )

            return {"status": "skipped"}

        membership = (
            db.query(ProjectMember)
            .filter(
                ProjectMember.project_id == task.project_id,
                ProjectMember.user_id == assignee_id,
            )
            .first()
        )

        if membership is None:
            return {"status": "skipped"}

        try:
            sent = send_task_assignment_email(
                task,
                assignee,
                assigner,
            )

        except smtplib.SMTPResponseException as exc:
            # Retry temporary SMTP failures, not permanent ones.
            if 400 <= exc.smtp_code < 500:
                raise self.retry(
                    exc=exc,
                    countdown=min(
                        60,
                        2 ** self.request.retries,
                    ),
                )

            raise

        return {
            "task_id": task_id,
            "status": "sent" if sent else "disabled",
        }
