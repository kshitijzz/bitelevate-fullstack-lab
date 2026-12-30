import os
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError

from datetime import date, datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from celery.schedules import crontab

from app.core import worker
from app.models import (
    Task,
    User,
    Workspace,
    Project,
    ProjectMember,
    ProjectRole,
)
from app.models.task import TaskStatus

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

@pytest.fixture
def overdue_context(regression_db, monkeypatch):
    """Create an isolated project with test users."""

    monkeypatch.setattr(
        worker,
        "SessionLocal",
        regression_db,
    )

    with regression_db() as db:

        workspace = Workspace(
            name="Overdue Test Workspace",
            slug="overdue-test-workspace",
        )

        db.add(workspace)
        db.flush()

        project = Project(
            name="Overdue Test Project",
            client_name="Test Client",
            workspace_id=workspace.id,
        )

        alice = User(
            name="Alice",
            email="alice@example.com",
        )

        bob = User(
            name="Bob",
            email="bob@example.com",
        )

        outsider = User(
            name="Outside User",
            email="outsider@example.com",
        )

        db.add_all([
            project,
            alice,
            bob,
            outsider,
        ])

        db.flush()

        db.add_all([
            ProjectMember(
                project_id=project.id,
                user_id=alice.id,
                role=ProjectRole.MEMBER.value,
            ),
            ProjectMember(
                project_id=project.id,
                user_id=bob.id,
                role=ProjectRole.MEMBER.value,
            ),
        ])

        context = {
            "project_id": project.id,
            "alice_id": alice.id,
            "bob_id": bob.id,
            "outsider_id": outsider.id,
        }

        db.commit()

    return context

def create_overdue_test_task(
    db,
    project_id,
    title,
    due_date,
    assignee_id=None,
    status=TaskStatus.TODO,
    deleted_at=None,
):
    task = Task(
        title=title,
        project_id=project_id,
        assignee_id=assignee_id,
        due_date=due_date,
        status=status,
        priority="HIGH",
        deleted_at=deleted_at,
    )

    db.add(task)
    db.flush()

    return task

def test_overdue_cron_schedule():
    entry = celery_app.conf.beat_schedule[
        "daily-overdue-task-digest"
    ]

    assert entry["task"] == (
        "app.core.worker.send_daily_overdue_digest"
    )

    schedule = entry["schedule"]

    assert isinstance(schedule, crontab)

    assert schedule.hour == {9}
    assert schedule.minute == {0}

    # Verify that it runs every day.
    assert schedule.day_of_week == set(range(7))
    assert schedule.day_of_month == set(range(1, 32))
    assert schedule.month_of_year == set(range(1, 13))

    assert (
        worker.send_daily_overdue_digest.name
        in celery_app.tasks
    )

def test_overdue_cron_query_filtering(
    regression_db,
    overdue_context,
):
    ctx = overdue_context

    today = date(2026, 12, 30)

    with regression_db() as db:

        cases = [
            (
                "Overdue task",
                today - timedelta(days=5),
                TaskStatus.TODO,
                ctx["alice_id"],
                None,
            ),
            (
                "Due today",
                today,
                TaskStatus.IN_PROGRESS,
                ctx["alice_id"],
                None,
            ),
            (
                "Due tomorrow",
                today + timedelta(days=1),
                TaskStatus.TODO,
                ctx["bob_id"],
                None,
            ),
            (
                "Future task",
                today + timedelta(days=2),
                TaskStatus.TODO,
                ctx["alice_id"],
                None,
            ),
            (
                "Completed task",
                today,
                TaskStatus.DONE,
                ctx["alice_id"],
                None,
            ),
            (
                "No deadline",
                None,
                TaskStatus.TODO,
                ctx["alice_id"],
                None,
            ),
            (
                "Deleted task",
                today,
                TaskStatus.TODO,
                ctx["alice_id"],
                datetime(2026, 12, 29),
            ),
            (
                "Unassigned task",
                today,
                TaskStatus.TODO,
                None,
                None,
            ),
            (
                "Outsider task",
                today,
                TaskStatus.TODO,
                ctx["outsider_id"],
                None,
            ),
        ]

        for title, due, status, assignee, deleted in cases:

            create_overdue_test_task(
                db=db,
                project_id=ctx["project_id"],
                title=title,
                due_date=due,
                assignee_id=assignee,
                status=status,
                deleted_at=deleted,
            )

        db.commit()

        records = worker.get_overdue_tasks(
            db,
            today,
        )

        titles = [
            task.title
            for task, user in records
        ]

        assert titles == [
            "Overdue task",
            "Due today",
            "Due tomorrow",
        ]

        assert len(records) == 3

@pytest.mark.parametrize(
    "today, expected_tomorrow",
    [
        (
            date(2026, 12, 31),
            date(2027, 1, 1),
        ),
        (
            date(2027, 1, 31),
            date(2027, 2, 1),
        ),
        (
            date(2028, 2, 28),
            date(2028, 2, 29),
        ),
        (
            date(2027, 2, 28),
            date(2027, 3, 1),
        ),
    ],
)
def test_overdue_cron_date_boundary(
    regression_db,
    overdue_context,
    today,
    expected_tomorrow,
):
    ctx = overdue_context

    with regression_db() as db:

        create_overdue_test_task(
            db,
            ctx["project_id"],
            "Boundary task",
            expected_tomorrow,
            ctx["alice_id"],
        )

        create_overdue_test_task(
            db,
            ctx["project_id"],
            "Beyond boundary",
            expected_tomorrow + timedelta(days=1),
            ctx["alice_id"],
        )

        db.commit()

        records = worker.get_overdue_tasks(
            db,
            today,
        )

        assert len(records) == 1

        assert records[0][0].title == "Boundary task"

def test_overdue_cron_groups_by_user(
    regression_db,
    overdue_context,
    monkeypatch,
):
    ctx = overdue_context

    today = datetime.now(
        ZoneInfo(worker.CELERY_TIMEZONE)
    ).date()

    with regression_db() as db:

        for title, assignee in [
            ("Alice task 1", ctx["alice_id"]),
            ("Alice task 2", ctx["alice_id"]),
            ("Bob task 1", ctx["bob_id"]),
        ]:
            create_overdue_test_task(
                db,
                ctx["project_id"],
                title,
                today,
                assignee,
            )

        db.commit()

    delivered = {}

    def capture_digest(user, tasks, digest_date):
        delivered[user.id] = {
            "titles": {
                task.title for task in tasks
            },
            "date": digest_date,
        }

        return True

    mock_send = Mock(side_effect=capture_digest)

    monkeypatch.setattr(
        worker,
        "send_overdue_digest_email",
        mock_send,
    )

    result = worker.send_daily_overdue_digest.run()

    assert result["total_tasks"] == 3
    assert result["total_users"] == 2
    assert result["emails_sent"] == 2
    assert result["emails_failed"] == 0
    assert result["emails_skipped"] == 0

    assert mock_send.call_count == 2

    assert delivered[ctx["alice_id"]]["titles"] == {
        "Alice task 1",
        "Alice task 2",
    }

    assert delivered[ctx["bob_id"]]["titles"] == {
        "Bob task 1",
    }

def test_overdue_cron_empty_results(
    overdue_context,
    monkeypatch,
):
    mock_send = Mock(return_value=True)

    monkeypatch.setattr(
        worker,
        "send_overdue_digest_email",
        mock_send,
    )

    result = worker.send_daily_overdue_digest.run()

    assert result["total_tasks"] == 0
    assert result["total_users"] == 0
    assert result["emails_sent"] == 0
    assert result["emails_failed"] == 0
    assert result["emails_skipped"] == 0

    mock_send.assert_not_called()

def test_overdue_cron_email_failure(
    regression_db,
    overdue_context,
    monkeypatch,
):
    ctx = overdue_context

    today = datetime.now(
        ZoneInfo(worker.CELERY_TIMEZONE)
    ).date()

    with regression_db() as db:

        create_overdue_test_task(
            db,
            ctx["project_id"],
            "Alice task",
            today - timedelta(days=1),
            ctx["alice_id"],
        )

        create_overdue_test_task(
            db,
            ctx["project_id"],
            "Bob task",
            today,
            ctx["bob_id"],
        )

        db.commit()

    def simulate_delivery(user, tasks, digest_date):

        if user.id == ctx["alice_id"]:
            raise ConnectionError(
                "SMTP connection failed"
            )

        return True

    mock_send = Mock(
        side_effect=simulate_delivery
    )

    monkeypatch.setattr(
        worker,
        "send_overdue_digest_email",
        mock_send,
    )

    result = worker.send_daily_overdue_digest.run()

    assert result["total_tasks"] == 2
    assert result["total_users"] == 2
    assert result["emails_sent"] == 1
    assert result["emails_failed"] == 1

    assert mock_send.call_count == 2

def test_overdue_cron_email_disabled(
    regression_db,
    overdue_context,
    monkeypatch,
):
    ctx = overdue_context

    monkeypatch.setenv(
        "EMAIL_ENABLED",
        "false",
    )

    today = datetime.now(
        ZoneInfo(worker.CELERY_TIMEZONE)
    ).date()

    with regression_db() as db:

        create_overdue_test_task(
            db,
            ctx["project_id"],
            "Pending task",
            today,
            ctx["alice_id"],
        )

        db.commit()

    mock_smtp = Mock()

    monkeypatch.setattr(
        "app.services.email_service.send_email_message",
        mock_smtp,
    )

    result = worker.send_daily_overdue_digest.run()

    assert result["total_tasks"] == 1
    assert result["total_users"] == 1
    assert result["emails_sent"] == 0
    assert result["emails_failed"] == 0
    assert result["emails_skipped"] == 1

    mock_smtp.assert_not_called()

def test_overdue_cron_digest_email_content(
    regression_db,
    overdue_context,
    monkeypatch,
):
    from app.services.email_service import (
        send_overdue_digest_email,
    )

    ctx = overdue_context

    today = date(2026, 12, 30)

    monkeypatch.setenv(
        "EMAIL_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "FRONTEND_URL",
        "http://localhost:3000",
    )

    mock_send = Mock()

    monkeypatch.setattr(
        "app.services.email_service.send_email_message",
        mock_send,
    )

    with regression_db() as db:

        user = db.get(
            User,
            ctx["alice_id"],
        )

        tasks = []

        for title, due in [
            (
                "Fix authentication",
                today - timedelta(days=1),
            ),
            (
                "Update dashboard",
                today,
            ),
            (
                "Write API tests",
                today + timedelta(days=1),
            ),
        ]:
            task = create_overdue_test_task(
                db,
                ctx["project_id"],
                title,
                due,
                user.id,
            )

            tasks.append(task)

        result = send_overdue_digest_email(
            user,
            tasks,
            today,
        )

        assert result is True

        mock_send.assert_called_once()

        message = mock_send.call_args.args[0]

        assert message["To"] == user.email

        assert "3 tasks" in message["Subject"]

        assert message.is_multipart()

        html = message.get_body(
            preferencelist=("html",)
        ).get_content()

        plain = message.get_body(
            preferencelist=("plain",)
        ).get_content()

        for task in tasks:
            assert task.title in html
            assert task.title in plain
            assert task.id in html

        assert "Overdue" in html
        assert "Due today" in html
        assert "Due tomorrow" in html