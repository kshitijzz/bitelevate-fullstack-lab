import uuid

import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


@pytest.fixture
def task_id():
    # Create a unique workspace
    ws_res = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Subtask Test Workspace",
            "slug": f"subtask-test-{uuid.uuid4().hex[:8]}"
        }
    )

    assert ws_res.status_code == 200
    ws_id = ws_res.json()["id"]

    # Create a project
    proj_res = client.post(
        "/api/v1/projects",
        json={
            "name": "Subtask Test Project",
            "client_name": "Test Client",
            "description": "Testing nested subtasks",
            "workspace_id": ws_id
        }
    )

    assert proj_res.status_code == 200
    project_id = proj_res.json()["id"]

    # Create a parent task
    task_res = client.post(
        "/api/v1/tasks",
        json={
            "title": "Implement Authentication",
            "status": "TODO",
            "project_id": project_id
        }
    )

    assert task_res.status_code == 200

    return task_res.json()["id"]


# Test 1: Create a subtask
def test_create_subtask(task_id):
    res = client.post(
        f"/api/v1/tasks/{task_id}/subtasks",
        json={"title": "Create login endpoint"}
    )

    assert res.status_code == 200

    data = res.json()

    assert data["title"] == "Create login endpoint"
    assert data["is_completed"] is False
    assert data["task_id"] == task_id
    assert "id" in data


# Test 2: Complete and uncomplete a subtask
def test_update_subtask(task_id):
    res = client.post(
        f"/api/v1/tasks/{task_id}/subtasks",
        json={"title": "Write unit tests"}
    )

    assert res.status_code == 200
    subtask_id = res.json()["id"]

    # Mark as completed
    update_res = client.patch(
        f"/api/v1/subtasks/{subtask_id}",
        json={"is_completed": True}
    )

    assert update_res.status_code == 200
    assert update_res.json()["is_completed"] is True

    # Mark as incomplete
    update_res = client.patch(
        f"/api/v1/subtasks/{subtask_id}",
        json={"is_completed": False}
    )

    assert update_res.status_code == 200
    assert update_res.json()["is_completed"] is False


# Test 3: Verify nested subtasks and persistence
def test_nested_subtasks(task_id):
    res = client.post(
        f"/api/v1/tasks/{task_id}/subtasks",
        json={"title": "Design database schema"}
    )

    assert res.status_code == 200
    subtask_id = res.json()["id"]

    update_res = client.patch(
        f"/api/v1/subtasks/{subtask_id}",
        json={"is_completed": True}
    )

    assert update_res.status_code == 200

    tasks_res = client.get("/api/v1/tasks")

    assert tasks_res.status_code == 200

    task = next(
        task for task in tasks_res.json()
        if task["id"] == task_id
    )

    assert len(task["subtasks"]) == 1
    assert task["subtasks"][0]["id"] == subtask_id
    assert task["subtasks"][0]["is_completed"] is True


# Test 4: Invalid parent task
def test_create_subtask_invalid_task():
    res = client.post(
        "/api/v1/tasks/non-existent-task/subtasks",
        json={"title": "Invalid subtask"}
    )

    assert res.status_code == 404


# Test 5: Invalid subtask ID
def test_update_invalid_subtask():
    res = client.patch(
        "/api/v1/subtasks/non-existent-subtask",
        json={"is_completed": True}
    )

    assert res.status_code == 404


# Test 6: Reject empty subtask title
def test_empty_subtask_title(task_id):
    res = client.post(
        f"/api/v1/tasks/{task_id}/subtasks",
        json={"title": "   "}
    )

    assert res.status_code == 422


# Test 7: Verify subtasks in cursor pagination
def test_paginated_subtasks(task_id):
    res = client.post(
        f"/api/v1/tasks/{task_id}/subtasks",
        json={"title": "Test pagination"}
    )

    assert res.status_code == 200

    tasks_res = client.get("/api/v1/tasks")
    assert tasks_res.status_code == 200

    task = next(
        task for task in tasks_res.json()
        if task["id"] == task_id
    )

    project_id = task["project_id"]

    page_res = client.get(
        f"/api/v1/projects/{project_id}/tasks?limit=10"
    )

    assert page_res.status_code == 200

    paginated_task = next(
        item for item in page_res.json()["items"]
        if item["id"] == task_id
    )

    assert len(paginated_task["subtasks"]) == 1
    assert paginated_task["subtasks"][0]["title"] == "Test pagination"