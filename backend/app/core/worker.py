import logging
import os

from celery import Celery

import smtplib
from app.services.report_service import (
    process_sprint_report,
)
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.models.task import TaskStatus

from celery.schedules import crontab

from app.database import SessionLocal
from app.models import Task, User, ProjectMember

from app.services.email_service import (
    send_task_assignment_email,
    send_overdue_digest_email,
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

CELERY_TIMEZONE = os.getenv(
    "CELERY_TIMEZONE",
    "UTC",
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
    timezone=CELERY_TIMEZONE,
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

    # Daily deadline reminder schedule.
    beat_schedule={
        "daily-overdue-task-digest": {
            "task": "app.core.worker.send_daily_overdue_digest",
            "schedule": crontab(hour=9, minute=0),
        },
    },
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

def get_overdue_tasks(db, today):
    """Find incomplete tasks due tomorrow or earlier."""

    tomorrow = today + timedelta(days=1)

    return (
        db.query(Task, User)
        .join(User, User.id == Task.assignee_id)
        .join(
            ProjectMember,
            (ProjectMember.project_id == Task.project_id)
            & (ProjectMember.user_id == User.id),
        )
        .filter(
            Task.due_date.isnot(None),
            Task.due_date <= tomorrow,
            Task.status != TaskStatus.DONE,
            Task.deleted_at.is_(None),
        )
        .order_by(Task.due_date.asc(), Task.id.asc())
        .all()
    )


@celery_app.task(
    name="app.core.worker.send_daily_overdue_digest"
)
def send_daily_overdue_digest() -> dict:
    """Send a daily deadline digest to eligible users."""

    today = datetime.now(
        ZoneInfo(CELERY_TIMEZONE)
    ).date()

    grouped_tasks = defaultdict(list)

    sent_count = 0
    failed_count = 0
    skipped_count = 0

    with SessionLocal() as db:

        records = get_overdue_tasks(db, today)

        for task, user in records:
            grouped_tasks[user.id].append((task, user))

        for user_id, items in grouped_tasks.items():

            user = items[0][1]
            tasks = [task for task, _ in items]

            try:
                sent = send_overdue_digest_email(
                    user,
                    tasks,
                    today,
                )

                if sent:
                    sent_count += 1
                else:
                    skipped_count += 1

            except Exception:
                failed_count += 1

                logger.exception(
                    "Failed to send overdue digest: user_id=%s",
                    user_id,
                )

    result = {
        "date": today.isoformat(),
        "total_tasks": len(records),
        "total_users": len(grouped_tasks),
        "emails_sent": sent_count,
        "emails_failed": failed_count,
        "emails_skipped": skipped_count,
    }

    logger.info("Daily overdue digest completed: %s", result)

    return result

# ============================================================
# Asynchronous sprint report generation
# ============================================================

@celery_app.task(
    name="app.core.worker.generate_sprint_report",
    track_started=True,
    ignore_result=False,
)
def generate_sprint_report(
    report_id: str,
) -> dict:
    """
    Generate and store a sprint report asynchronously.

    PostgreSQL is the source of truth for report status.
    """

    return process_sprint_report(
        report_id
    )