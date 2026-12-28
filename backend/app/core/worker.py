import logging
import os

from celery import Celery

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