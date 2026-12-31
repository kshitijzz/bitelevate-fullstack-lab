from uuid import uuid4

import pytest


@pytest.fixture
def client(authenticated_client):
    return authenticated_client


def create_project(client, name="Audit Test Project"):
    workspace_response = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Audit Test Workspace",
            "slug": f"audit-{uuid4().hex[:8]}",
        },
    )

    assert workspace_response.status_code == 200

    project_response = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "client_name": "Audit Test Client",
            "workspace_id": workspace_response.json()["id"],
        },
    )

    assert project_response.status_code == 200

    return project_response.json()


def create_task(client, project_id, priority="MEDIUM"):
    response = client.post(
        "/api/v1/tasks",
        json={
            "title": "Audit Test Task",
            "description": "Testing automatic audit logging",
            "project_id": project_id,
            "status": "TODO",
            "priority": priority,
        },
    )

    assert response.status_code == 200

    return response.json()


def get_activity(client, project_id):
    response = client.get(
        f"/api/v1/projects/{project_id}/activity"
    )

    assert response.status_code == 200

    return response.json()


def test_task_creation_audit_log(client):
    project = create_project(client)
    task = create_task(client, project["id"], "HIGH")

    activity = get_activity(client, project["id"])

    assert len(activity) == 1

    log = activity[0]

    assert log["action"] == "TASK_CREATED"
    assert log["entity_id"] == task["id"]
    assert log["entity_name"] == task["title"]
    assert log["entity_type"].lower() == "task"
    assert log["project_id"] == project["id"]
    assert log["actor_id"] is not None
    assert log["actor_name"] == "Regression Tester"
    assert log["old_value"] is None
    assert log["new_value"]["title"] == task["title"]
    assert log["new_value"]["status"] == "TODO"
    assert log["new_value"]["priority"] == "HIGH"
    assert log["timestamp"] is not None


def test_task_movement_audit_log(client):
    project = create_project(client)
    task = create_task(client, project["id"])

    response = client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"status": "IN_PROGRESS"},
    )

    assert response.status_code == 200

    activity = get_activity(client, project["id"])

    assert len(activity) == 2

    log = activity[0]

    assert log["action"] == "TASK_MOVED"
    assert log["entity_id"] == task["id"]
    assert log["old_value"]["status"] == "TODO"
    assert log["new_value"]["status"] == "IN_PROGRESS"


def test_priority_change_audit_log(client):
    project = create_project(client)
    task = create_task(client, project["id"])

    response = client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"priority": "HIGH"},
    )

    assert response.status_code == 200

    activity = get_activity(client, project["id"])

    assert len(activity) == 2

    log = activity[0]

    assert log["action"] == "TASK_PRIORITY_CHANGED"
    assert log["old_value"]["priority"] == "MEDIUM"
    assert log["new_value"]["priority"] == "HIGH"


def test_task_update_audit_log(client):
    project = create_project(client)
    task = create_task(client, project["id"])

    response = client.patch(
    f"/api/v1/tasks/{task['id']}",
    json={
        "title": "Updated Audit Task",
        "description": "Updated description",
        "version": task["version"],
    },
    )

    assert response.status_code == 200

    activity = get_activity(client, project["id"])

    assert len(activity) == 3

    update_logs = [
        log for log in activity
        if log["action"] == "TASK_UPDATED"
    ]

    assert len(update_logs) == 2

    title_log = next(
        log for log in update_logs
        if "title" in log["new_value"]
    )

    assert title_log["entity_id"] == task["id"]
    assert title_log["old_value"]["title"] == "Audit Test Task"
    assert title_log["new_value"]["title"] == "Updated Audit Task"

    description_log = next(
        log for log in update_logs
        if "description" in log["new_value"]
    )

    assert description_log["entity_id"] == task["id"]

    assert (
        description_log["old_value"]["description"]
        == "Testing automatic audit logging"
    )

    assert (
        description_log["new_value"]["description"]
        == "Updated description"
    )

    assert activity[-1]["action"] == "TASK_CREATED"

def test_no_audit_log_for_unchanged_values(client):
    project = create_project(client)
    task = create_task(client, project["id"])

    response = client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={
            "status": "TODO",
            "priority": "MEDIUM",
        },
    )

    assert response.status_code == 200

    activity = get_activity(client, project["id"])

    assert len(activity) == 1
    assert activity[0]["action"] == "TASK_CREATED"


def test_activity_feed_project_isolation(client):
    project_one = create_project(client, "Project One")
    project_two = create_project(client, "Project Two")

    task_one = create_task(client, project_one["id"])
    task_two = create_task(client, project_two["id"])

    activity_one = get_activity(client, project_one["id"])
    activity_two = get_activity(client, project_two["id"])

    assert len(activity_one) == 1
    assert len(activity_two) == 1

    assert activity_one[0]["entity_id"] == task_one["id"]
    assert activity_two[0]["entity_id"] == task_two["id"]

    assert activity_one[0]["project_id"] == project_one["id"]
    assert activity_two[0]["project_id"] == project_two["id"]


def test_activity_feed_chronological_order(client):
    project = create_project(client)
    task = create_task(client, project["id"])

    for status in ["IN_PROGRESS", "DONE"]:
        response = client.patch(
            f"/api/v1/tasks/{task['id']}",
            json={"status": status},
        )

        assert response.status_code == 200

    activity = get_activity(client, project["id"])

    assert len(activity) == 3

    assert activity[0]["new_value"]["status"] == "DONE"
    assert activity[1]["new_value"]["status"] == "IN_PROGRESS"
    assert activity[2]["action"] == "TASK_CREATED"


def test_activity_feed_requires_authentication(client):
    project = create_project(client)

    authorization = client.headers.pop("Authorization", None)

    try:
        response = client.get(
            f"/api/v1/projects/{project['id']}/activity"
        )

        assert response.status_code == 401

    finally:
        if authorization:
            client.headers["Authorization"] = authorization


def test_activity_feed_denies_non_member(client):
    project = create_project(client)

    original_authorization = client.headers.get("Authorization")

    email = f"outsider-{uuid4().hex[:8]}@example.com"

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Outside User",
            "email": email,
            "password": "Secure@123",
        },
    )

    assert register_response.status_code == 201

    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "Secure@123",
        },
    )

    assert login_response.status_code == 200

    outsider_token = login_response.json()["access_token"]

    try:
        client.headers["Authorization"] = (
            f"Bearer {outsider_token}"
        )

        response = client.get(
            f"/api/v1/projects/{project['id']}/activity"
        )

        assert response.status_code == 403

    finally:
        if original_authorization:
            client.headers["Authorization"] = original_authorization
        else:
            client.headers.pop("Authorization", None)


def test_activity_feed_limit(client):
    project = create_project(client)

    for _ in range(3):
        create_task(client, project["id"])

    response = client.get(
        f"/api/v1/projects/{project['id']}/activity",
        params={"limit": 2},
    )

    assert response.status_code == 200
    assert len(response.json()) == 2


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_activity_feed_invalid_limit(client, limit):
    project = create_project(client)

    response = client.get(
        f"/api/v1/projects/{project['id']}/activity",
        params={"limit": limit},
    )

    assert response.status_code == 422


def test_empty_activity_feed(client):
    project = create_project(client)

    activity = get_activity(client, project["id"])

    assert activity == []