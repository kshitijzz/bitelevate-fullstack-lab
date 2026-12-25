from uuid import uuid4

import pytest

from sqlalchemy.orm.exc import StaleDataError

from app.models import Task, ProjectMember, ProjectRole
from app.core.security import decode_access_token
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture
def concurrency_task(authenticated_client):
    """Create an isolated workspace, project and task."""

    client = authenticated_client

    workspace = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Concurrency Test Workspace",
            "slug": f"concurrency-{uuid4().hex}",
        },
    )

    assert workspace.status_code == 200, workspace.text

    project = client.post(
        "/api/v1/projects",
        json={
            "name": "Concurrency Test Project",
            "client_name": "Test Client",
            "workspace_id": workspace.json()["id"],
        },
    )

    assert project.status_code == 200, project.text

    project_id = project.json()["id"]

    task = client.post(
        "/api/v1/tasks",
        json={
            "title": "Concurrent Editing Task",
            "description": "Original description",
            "status": "TODO",
            "project_id": project_id,
        },
    )

    assert task.status_code == 200, task.text

    return task.json()


def test_task_initial_version(concurrency_task):
    """New tasks must start at version 1."""

    assert concurrency_task["version"] == 1


def test_update_with_correct_version(
    authenticated_client,
    concurrency_task,
):
    """A matching version must allow the update."""

    task = concurrency_task

    response = authenticated_client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={
            "description": "Updated description",
            "version": task["version"],
        },
    )

    assert response.status_code == 200, response.text

    updated = response.json()

    assert updated["description"] == "Updated description"
    assert updated["version"] == task["version"] + 1


def test_stale_version_returns_conflict(
    authenticated_client,
    concurrency_task,
):
    """A stale client must receive HTTP 409."""

    client = authenticated_client
    task = concurrency_task

    url = f"/api/v1/tasks/{task['id']}"

    original_version = task["version"]

    # User A saves first.
    first_update = client.patch(
        url,
        json={
            "description": "User A description",
            "version": original_version,
        },
    )

    assert first_update.status_code == 200, first_update.text

    # User B attempts to save the original version.
    second_update = client.patch(
        url,
        json={
            "description": "User B description",
            "version": original_version,
        },
    )

    assert second_update.status_code == 409

    detail = second_update.json()["detail"]

    assert detail["code"] == "TASK_VERSION_CONFLICT"


def test_conflict_returns_latest_task(
    authenticated_client,
    concurrency_task,
):
    """Conflict responses must contain the latest task."""

    client = authenticated_client
    task = concurrency_task

    url = f"/api/v1/tasks/{task['id']}"

    first_update = client.patch(
        url,
        json={
            "description": "Latest server description",
            "version": task["version"],
        },
    )

    assert first_update.status_code == 200

    conflict = client.patch(
        url,
        json={
            "description": "Outdated local description",
            "version": task["version"],
        },
    )

    assert conflict.status_code == 409

    current_task = conflict.json()["detail"]["current_task"]

    assert current_task["id"] == task["id"]

    assert (
        current_task["description"]
        == "Latest server description"
    )

    assert (
        current_task["version"]
        == first_update.json()["version"]
    )


def test_description_update_requires_version(
    authenticated_client,
    concurrency_task,
):
    """Description edits without a version must be rejected."""

    response = authenticated_client.patch(
        f"/api/v1/tasks/{concurrency_task['id']}",
        json={
            "description": "Update without version",
        },
    )

    assert response.status_code == 422, response.text


def test_conflict_preserves_saved_description(
    authenticated_client,
    concurrency_task,
):
    """Rejected updates must not overwrite committed data."""

    client = authenticated_client
    task = concurrency_task

    url = f"/api/v1/tasks/{task['id']}"

    first_update = client.patch(
        url,
        json={
            "description": "Successfully saved description",
            "version": task["version"],
        },
    )

    assert first_update.status_code == 200

    conflict = client.patch(
        url,
        json={
            "description": "This must not overwrite",
            "version": task["version"],
        },
    )

    assert conflict.status_code == 409

    response = client.get(
        "/api/v1/tasks",
        params={
            "project_id": task["project_id"],
        },
    )

    assert response.status_code == 200

    saved_task = next(
        item
        for item in response.json()
        if item["id"] == task["id"]
    )

    assert (
        saved_task["description"]
        == "Successfully saved description"
    )

    assert saved_task["version"] == task["version"] + 1


def test_retry_with_latest_version(
    authenticated_client,
    concurrency_task,
):
    """A resolved conflict can be saved using the latest version."""

    client = authenticated_client
    task = concurrency_task

    url = f"/api/v1/tasks/{task['id']}"

    first_update = client.patch(
        url,
        json={
            "description": "User A changes",
            "version": task["version"],
        },
    )

    assert first_update.status_code == 200

    conflict = client.patch(
        url,
        json={
            "description": "User B changes",
            "version": task["version"],
        },
    )

    assert conflict.status_code == 409

    latest_task = conflict.json()["detail"]["current_task"]

    # Simulate the user resolving the conflict.
    resolved_update = client.patch(
        url,
        json={
            "description": "Merged User A and User B changes",
            "version": latest_task["version"],
        },
    )

    assert resolved_update.status_code == 200

    resolved_task = resolved_update.json()

    assert (
        resolved_task["description"]
        == "Merged User A and User B changes"
    )

    assert (
        resolved_task["version"]
        == latest_task["version"] + 1
    )


def test_rejected_update_does_not_create_audit_log(
    authenticated_client,
    concurrency_task,
):
    """A rejected update must not create an audit entry."""

    client = authenticated_client
    task = concurrency_task

    url = f"/api/v1/tasks/{task['id']}"

    activity_url = (
        f"/api/v1/projects/{task['project_id']}/activity"
    )

    first_update = client.patch(
        url,
        json={
            "description": "Valid description update",
            "version": task["version"],
        },
    )

    assert first_update.status_code == 200

    before = client.get(activity_url)

    assert before.status_code == 200

    conflict = client.patch(
        url,
        json={
            "description": "Rejected description update",
            "version": task["version"],
        },
    )

    assert conflict.status_code == 409

    after = client.get(activity_url)

    assert after.status_code == 200

    assert after.json() == before.json()


def test_status_update_increments_version(
    authenticated_client,
    concurrency_task,
):
    """Kanban movements must also advance the task version."""

    task = concurrency_task

    response = authenticated_client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={
            "status": "IN_PROGRESS",
        },
    )

    assert response.status_code == 200, response.text

    updated = response.json()

    assert updated["status"] == "IN_PROGRESS"
    assert updated["version"] == task["version"] + 1


def test_priority_update_increments_version(
    authenticated_client,
    concurrency_task,
):
    """Priority changes must also advance the task version."""

    task = concurrency_task

    response = authenticated_client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={
            "priority": "HIGH",
        },
    )

    assert response.status_code == 200, response.text

    updated = response.json()

    assert updated["priority"] == "HIGH"
    assert updated["version"] == task["version"] + 1


def test_database_rejects_concurrent_stale_write(
    regression_db,
    concurrency_task,
):
    """SQLAlchemy must reject writes from a stale session."""

    task_id = concurrency_task["id"]

    with regression_db() as session_a, \
            regression_db() as session_b:

        # Both sessions load the same task version.
        task_a = session_a.get(Task, task_id)
        task_b = session_b.get(Task, task_id)

        assert task_a is not None
        assert task_b is not None

        assert task_a.version == task_b.version

        original_version = task_a.version

        # Session A commits its changes first.
        task_a.description = "Session A committed changes"

        session_a.commit()

        # Session B still holds the old version.
        task_b.description = "Session B stale changes"

        with pytest.raises(StaleDataError):
            session_b.commit()

        session_b.rollback()

        # Verify that Session A's changes remain intact.
        with regression_db() as verification_session:

            saved_task = verification_session.get(
                Task,
                task_id,
            )

            assert (
                saved_task.description
                == "Session A committed changes"
            )

            assert (
                saved_task.version
                == original_version + 1
            )

# Editing-context endpoint regression tests.

def test_editing_context_returns_snapshot(authenticated_client, concurrency_task):
    task = concurrency_task
    response = authenticated_client.get(f"/api/v1/tasks/{task['id']}/editing-context")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["task"] == task
    token = authenticated_client.headers["Authorization"].split()[1]
    assert data["current_user_id"] == decode_access_token(token)["sub"]
    assert "no-store" in response.headers.get("cache-control", "")


def test_editing_context_returns_latest_version(authenticated_client, concurrency_task):
    url = f"/api/v1/tasks/{concurrency_task['id']}"
    updated = authenticated_client.patch(url, json={
        "description": "Latest editing snapshot",
        "version": concurrency_task["version"],
    })
    assert updated.status_code == 200, updated.text
    response = authenticated_client.get(f"{url}/editing-context")
    assert response.status_code == 200, response.text
    assert response.json()["task"] == updated.json()
    assert response.json()["task"]["version"] == concurrency_task["version"] + 1


def test_editing_context_requires_authentication(concurrency_task):
    with TestClient(app, base_url="https://testserver") as client:
        response = client.get(f"/api/v1/tasks/{concurrency_task['id']}/editing-context")
    assert response.status_code == 401, response.text


@pytest.fixture
def editing_context_second_user(authenticated_client):
    email = f"context-{uuid4().hex}@example.com"
    password = "Secure@123"
    with TestClient(app, base_url="https://testserver") as client:
        registered = client.post("/api/v1/auth/register", json={
            "name": "Editing Context Tester", "email": email, "password": password,
        })
        assert registered.status_code == 201, registered.text
        login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.text

        # Authenticate subsequent requests as the second user.
        access_token = login.json()["access_token"]
        client.headers.update({"Authorization": f"Bearer {access_token}"})
        assert decode_access_token(access_token)["sub"] == registered.json()["id"]

        yield client, registered.json()["id"]


def test_editing_context_rejects_nonmember(concurrency_task, editing_context_second_user):
    client, _ = editing_context_second_user
    response = client.get(f"/api/v1/tasks/{concurrency_task['id']}/editing-context")
    assert response.status_code == 403, response.text


def test_editing_context_allows_viewer(concurrency_task, editing_context_second_user, regression_db):
    client, user_id = editing_context_second_user
    with regression_db() as db:
        db.add(ProjectMember(project_id=concurrency_task["project_id"],
                             user_id=user_id, role=ProjectRole.VIEWER.value))
        db.commit()
    url = f"/api/v1/tasks/{concurrency_task['id']}"
    response = client.get(f"{url}/editing-context")
    assert response.status_code == 200, response.text
    assert response.json()["current_user_id"] == user_id
    assert response.json()["task"] == concurrency_task
    denied = client.patch(url, json={"description": "Forbidden edit", "version": concurrency_task["version"]})
    assert denied.status_code == 403, denied.text


def test_editing_context_rejects_deleted_task(authenticated_client, concurrency_task):
    url = f"/api/v1/tasks/{concurrency_task['id']}"
    deleted = authenticated_client.delete(url)
    assert deleted.status_code == 204, deleted.text
    response = authenticated_client.get(f"{url}/editing-context")
    assert response.status_code == 404, response.text


def test_editing_context_rejects_missing_task(authenticated_client):
    response = authenticated_client.get(f"/api/v1/tasks/{uuid4()}/editing-context")
    assert response.status_code == 404, response.text
