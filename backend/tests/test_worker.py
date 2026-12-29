import os
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError

from app.main import app
from app.database import get_db
from app.core.worker import (
    celery_app,
    send_welcome_notification,
)


@pytest.fixture
def registration_client(regression_db, monkeypatch):
    def override_get_db():
        with regression_db() as db:
            yield db

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        override_get_db,
    )

    with TestClient(app) as client:
        yield client


def registration_payload():
    return {
        "name": "Worker Test User",
        "email": f"{uuid4().hex}@example.com",
        "password": "Secure@123",
    }


def test_celery_configuration():
    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.result_serializer == "json"
    assert celery_app.conf.accept_content == ["json"]

    assert (
        send_welcome_notification.name
        in celery_app.tasks
    )


def test_welcome_notification_task():
    user_id = str(uuid4())

    result = send_welcome_notification.run(user_id)

    assert result["user_id"] == user_id
    assert result["status"] == "success"
    assert result["message"] == (
        "Welcome notification processed"
    )


def test_registration_enqueues_notification(
    registration_client,
    mock_welcome_notification,
):
    response = registration_client.post(
        "/api/v1/auth/register",
        json=registration_payload(),
    )

    assert response.status_code == 201, response.text

    user_id = response.json()["id"]

    mock_welcome_notification.assert_called_once_with(
        user_id
    )


def test_duplicate_registration_does_not_enqueue(
    registration_client,
    mock_welcome_notification,
):
    payload = registration_payload()

    first_response = registration_client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert first_response.status_code == 201

    mock_welcome_notification.reset_mock()

    second_response = registration_client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert second_response.status_code == 409

    mock_welcome_notification.assert_not_called()


def test_registration_survives_broker_failure(
    registration_client,
    mock_welcome_notification,
):
    mock_welcome_notification.side_effect = (
        OperationalError("Redis unavailable")
    )

    response = registration_client.post(
        "/api/v1/auth/register",
        json=registration_payload(),
    )

    assert response.status_code == 201, response.text

    mock_welcome_notification.assert_called_once()


@pytest.mark.skipif(
    os.getenv("RUN_CELERY_INTEGRATION") != "1",
    reason="Requires running Redis and Celery worker",
)
def test_real_async_worker_execution():
    user_id = str(uuid4())

    # Ensure this is not an eager/local execution.
    assert not celery_app.conf.task_always_eager

    # Publish directly, bypassing the mocked delay().
    result = send_welcome_notification.apply_async(
        args=[user_id],
    )

    assert result.id is not None

    try:
        payload = result.get(timeout=15)

        assert result.successful()
        assert payload["user_id"] == user_id
        assert payload["status"] == "success"

    finally:
        result.forget()