
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.email_service import (
    build_task_url,
    render_task_assignment_email,
    send_task_assignment_email,
)


@pytest.fixture
def email_data():
    task = SimpleNamespace(
        id="task-123",
        project_id="project-123",
        title="Implement authentication API",
        priority="HIGH",
    )

    assignee = SimpleNamespace(
        id="user-123",
        name="Alex",
        email="alex@example.com",
    )

    assigner = SimpleNamespace(
        id="user-456",
        name="Project Manager",
        email="manager@example.com",
    )

    return task, assignee, assigner


def test_task_url(email_data, monkeypatch):
    task, _, _ = email_data

    monkeypatch.setenv(
        "FRONTEND_URL",
        "http://localhost:3000",
    )

    url = build_task_url(task)

    assert url == (
        "http://localhost:3000/dashboard"
        "?project_id=project-123&task_id=task-123"
    )


def test_email_template_contains_task_details(email_data):
    task, assignee, assigner = email_data

    html = render_task_assignment_email(
        task,
        assignee,
        assigner,
    )

    assert task.title in html
    assert assignee.name in html
    assert assigner.name in html
    assert "HIGH" in html
    assert "View Task" in html
    assert "task-123" in html


@pytest.mark.parametrize(
    "priority, expected_color",
    [
        ("HIGH", "#991b1b"),
        ("MEDIUM", "#92400e"),
        ("LOW", "#166534"),
    ],
)
def test_priority_badge(
    email_data,
    priority,
    expected_color,
):
    task, assignee, assigner = email_data
    task.priority = priority

    html = render_task_assignment_email(
        task,
        assignee,
        assigner,
    )

    assert priority in html
    assert expected_color in html


def test_email_template_escapes_html(email_data):
    task, assignee, assigner = email_data

    task.title = "<script>alert('test')</script>"

    html = render_task_assignment_email(
        task,
        assignee,
        assigner,
    )

    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_email_dispatch(email_data, monkeypatch):
    task, assignee, assigner = email_data

    monkeypatch.setenv("EMAIL_ENABLED", "true")
    monkeypatch.setenv("SMTP_HOST", "localhost")
    monkeypatch.setenv("SMTP_PORT", "1025")
    monkeypatch.setenv("SMTP_USE_TLS", "false")
    monkeypatch.setenv("SMTP_USE_SSL", "false")
    monkeypatch.setenv("SMTP_USERNAME", "")

    with patch(
        "app.services.email_service.smtplib.SMTP"
    ) as mock_smtp:

        smtp_connection = MagicMock()

        mock_smtp.return_value.__enter__.return_value = (
            smtp_connection
        )

        result = send_task_assignment_email(
            task,
            assignee,
            assigner,
        )

        assert result is True

        smtp_connection.send_message.assert_called_once()

        message = (
            smtp_connection.send_message.call_args.args[0]
        )

        assert message["To"] == assignee.email
        assert task.title in message["Subject"]
        assert message.is_multipart()

        html_part = message.get_body(
            preferencelist=("html",)
        )

        assert task.title in html_part.get_content()


def test_disabled_email_does_not_connect(
    email_data,
    monkeypatch,
):
    task, assignee, assigner = email_data

    monkeypatch.setenv("EMAIL_ENABLED", "false")

    with patch(
        "app.services.email_service.smtplib.SMTP"
    ) as mock_smtp:

        result = send_task_assignment_email(
            task,
            assignee,
            assigner,
        )

        assert result is False
        mock_smtp.assert_not_called()


def test_enqueue_assignment_notification(
    monkeypatch,
    mock_assignment_notification,
):
    from app.main import enqueue_task_assignment_email

    monkeypatch.setenv("EMAIL_ENABLED", "true")

    enqueue_task_assignment_email(
        "task-123",
        "user-123",
        "user-456",
    )

    mock_assignment_notification.assert_called_once_with(
        "task-123",
        "user-123",
        "user-456",
    )


def test_broker_failure_does_not_raise(
    monkeypatch,
    mock_assignment_notification,
):
    from app.main import enqueue_task_assignment_email

    monkeypatch.setenv("EMAIL_ENABLED", "true")

    mock_assignment_notification.side_effect = (
        ConnectionError("Redis unavailable")
    )

    enqueue_task_assignment_email(
        "task-123",
        "user-123",
        "user-456",
    )

    mock_assignment_notification.assert_called_once()

@pytest.fixture
def assignment_context(
    authenticated_client,
    regression_db,
    monkeypatch,
    mock_assignment_notification,
):
    from app.models import User, ProjectMember, ProjectRole

    client = authenticated_client

    workspace = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Email Test Workspace",
            "slug": "email-test-workspace",
        },
    )

    assert workspace.status_code in (200, 201), workspace.text

    project = client.post(
        "/api/v1/projects",
        json={
            "name": "Email Test Project",
            "client_name": "Test Client",
            "workspace_id": workspace.json()["id"],
        },
    )

    assert project.status_code in (200, 201), project.text

    project_id = project.json()["id"]

    with regression_db() as db:
        actor = db.query(User).filter_by(
            email="regression@example.com"
        ).one()

        member = User(
            name="Project Member",
            email="member@example.com",
        )

        outsider = User(
            name="Outside User",
            email="outsider@example.com",
        )

        db.add_all([member, outsider])
        db.flush()

        db.add(
            ProjectMember(
                project_id=project_id,
                user_id=member.id,
                role=ProjectRole.MEMBER.value,
            )
        )

        context = {
            "client": client,
            "project_id": project_id,
            "actor_id": actor.id,
            "member_id": member.id,
            "outsider_id": outsider.id,
            "mock_dispatch": mock_assignment_notification,
        }

        db.commit()

    monkeypatch.setenv("EMAIL_ENABLED", "true")

    return context


def create_test_task(context, assignee_id=None):
    response = context["client"].post(
        "/api/v1/tasks",
        json={
            "title": "Email Notification Test",
            "project_id": context["project_id"],
            "status": "TODO",
            "priority": "HIGH",
            "assignee_id": assignee_id,
            "labels": [],
        },
    )

    assert response.status_code in (200, 201), response.text

    return response.json()


def test_create_assigned_task_enqueues_email(
    assignment_context,
):
    ctx = assignment_context

    task = create_test_task(ctx, ctx["member_id"])

    ctx["mock_dispatch"].assert_called_once_with(
        task["id"],
        ctx["member_id"],
        ctx["actor_id"],
    )


def test_create_unassigned_task_does_not_enqueue(
    assignment_context,
):
    ctx = assignment_context

    create_test_task(ctx)

    ctx["mock_dispatch"].assert_not_called()


def test_assignment_and_reassignment_enqueue_email(
    assignment_context,
):
    ctx = assignment_context
    client = ctx["client"]
    dispatch = ctx["mock_dispatch"]

    task = create_test_task(ctx)
    url = f"/api/v1/tasks/{task['id']}"

    # Assign an existing task.
    response = client.patch(
        url,
        json={"assignee_id": ctx["member_id"]},
    )

    assert response.status_code == 200, response.text

    dispatch.assert_called_once_with(
        task["id"],
        ctx["member_id"],
        ctx["actor_id"],
    )

    dispatch.reset_mock()

    # Reassign to another project member.
    response = client.patch(
        url,
        json={"assignee_id": ctx["actor_id"]},
    )

    assert response.status_code == 200, response.text

    dispatch.assert_called_once_with(
        task["id"],
        ctx["actor_id"],
        ctx["actor_id"],
    )


def test_unchanged_assignee_does_not_enqueue(
    assignment_context,
):
    ctx = assignment_context

    task = create_test_task(ctx, ctx["member_id"])

    ctx["mock_dispatch"].reset_mock()

    response = ctx["client"].patch(
        f"/api/v1/tasks/{task['id']}",
        json={"assignee_id": ctx["member_id"]},
    )

    assert response.status_code == 200, response.text

    ctx["mock_dispatch"].assert_not_called()


def test_unassigning_task_does_not_enqueue(
    assignment_context,
):
    ctx = assignment_context

    task = create_test_task(ctx, ctx["member_id"])

    ctx["mock_dispatch"].reset_mock()

    response = ctx["client"].patch(
        f"/api/v1/tasks/{task['id']}",
        json={"assignee_id": None},
    )

    assert response.status_code == 200, response.text
    assert response.json()["assignee_id"] is None

    ctx["mock_dispatch"].assert_not_called()


def test_priority_update_does_not_enqueue(
    assignment_context,
):
    ctx = assignment_context

    task = create_test_task(ctx, ctx["member_id"])

    ctx["mock_dispatch"].reset_mock()

    response = ctx["client"].patch(
        f"/api/v1/tasks/{task['id']}",
        json={"priority": "LOW"},
    )

    assert response.status_code == 200, response.text

    ctx["mock_dispatch"].assert_not_called()


def test_invalid_assignee_does_not_enqueue(
    assignment_context,
):
    ctx = assignment_context

    task = create_test_task(ctx)

    response = ctx["client"].patch(
        f"/api/v1/tasks/{task['id']}",
        json={"assignee_id": ctx["outsider_id"]},
    )

    assert response.status_code == 400

    ctx["mock_dispatch"].assert_not_called()


def test_assignment_version_conflict_does_not_enqueue(
    assignment_context,
):
    ctx = assignment_context

    task = create_test_task(ctx)

    url = f"/api/v1/tasks/{task['id']}"

    response = ctx["client"].patch(
        url,
        json={"priority": "LOW"},
    )

    assert response.status_code == 200, response.text

    response = ctx["client"].patch(
        url,
        json={
            "assignee_id": ctx["member_id"],
            "version": task["version"],
        },
    )

    assert response.status_code == 409

    ctx["mock_dispatch"].assert_not_called()
