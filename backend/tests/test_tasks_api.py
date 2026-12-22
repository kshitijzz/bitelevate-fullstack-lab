from uuid import uuid4
import pytest

from datetime import datetime, timezone, timedelta

def test_soft_delete(authenticated_client):
    client = authenticated_client
    workspace = client.post('/api/v1/workspaces', json={'name': 'Soft Delete Test Workspace', 'slug': f'soft-delete-{uuid4().hex}'})
    assert workspace.status_code == 200, workspace.text
    project = client.post('/api/v1/projects', json={'name': 'Soft Delete Test Project', 'client_name': 'Test Client', 'workspace_id': workspace.json()['id']})
    assert project.status_code == 200, project.text
    project_id = project.json()['id']
    task = client.post('/api/v1/tasks', json={'title': 'Restore this task', 'status': 'IN_PROGRESS', 'project_id': project_id})
    assert task.status_code == 200, task.text
    task_id = task.json()['id']
    task_url = f'/api/v1/tasks/{task_id}'
    project_tasks_url = f'/api/v1/projects/{project_id}/tasks'
    subtask = client.post(f'{task_url}/subtasks', json={'title': 'Keep this checklist item'})
    assert subtask.status_code == 200, subtask.text
    deleted = client.delete(task_url)
    assert deleted.status_code == 204, deleted.text
    tasks = client.get('/api/v1/tasks', params={'project_id': project_id})
    assert tasks.status_code == 200, tasks.text
    assert tasks.json() == []
    page = client.get(project_tasks_url)
    assert page.status_code == 200, page.text
    assert page.json()['items'] == []
    restored = client.post(f'{task_url}/restore')
    assert restored.status_code == 200, restored.text
    restored_task = restored.json()
    assert restored_task['id'] == task_id
    assert restored_task['status'] == 'IN_PROGRESS'
    assert restored_task['subtasks'] == [subtask.json()]
    tasks = client.get('/api/v1/tasks', params={'project_id': project_id})
    assert tasks.status_code == 200, tasks.text
    assert [item['id'] for item in tasks.json()] == [task_id]
    page = client.get(project_tasks_url)
    assert page.status_code == 200, page.text
    assert [item['id'] for item in page.json()['items']] == [task_id]
@pytest.fixture
def filter_test_data(authenticated_client):
    client = authenticated_client

    # Create a workspace.
    workspace_response = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Filter Test Workspace",
            "slug": f"filter-test-{uuid4().hex[:8]}",
        },
    )

    assert workspace_response.status_code == 200

    workspace_id = workspace_response.json()["id"]

    # Create a project.
    project_response = client.post(
        "/api/v1/projects",
        json={
            "name": "Filter Test Project",
            "client_name": "Test Client",
            "workspace_id": workspace_id,
        },
    )

    assert project_response.status_code == 200

    project_id = project_response.json()["id"]

    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)

    # Create an initial task to retrieve the current user ID.
    initial_response = client.post(
        "/api/v1/tasks",
        json={
            "title": "Build Login API",
            "project_id": project_id,
            "priority": "HIGH",
            "status": "TODO",
            "labels": ["backend", "auth"],
            "due_date": yesterday.isoformat(),
        },
    )

    assert initial_response.status_code == 200

    initial_task = initial_response.json()

    context_response = client.get(
        f"/api/v1/tasks/{initial_task['id']}/editing-context"
    )

    assert context_response.status_code == 200

    user_id = context_response.json()["current_user_id"]

    # Assign the initial task to the authenticated user.
    assign_response = client.patch(
        f"/api/v1/tasks/{initial_task['id']}",
        json={"assignee_id": user_id},
    )

    assert assign_response.status_code == 200

    tasks = {
        "login": assign_response.json(),
    }

    task_payloads = {
        "navbar": {
            "title": "Fix Navbar",
            "priority": "MEDIUM",
            "labels": ["frontend", "bug"],
            "due_date": today.isoformat(),
            "status": "IN_PROGRESS",
        },
        "database": {
            "title": "Optimize Database",
            "priority": "HIGH",
            "labels": ["backend"],
            "assignee_id": user_id,
            "due_date": today.isoformat(),
            "status": "IN_PROGRESS",
        },
        "docs": {
            "title": "Update Documentation",
            "priority": "LOW",
            "labels": ["docs"],
            "due_date": tomorrow.isoformat(),
            "status": "TODO",
        },
        "completed": {
            "title": "Completed Bug Fix",
            "priority": "HIGH",
            "labels": ["bug"],
            "due_date": yesterday.isoformat(),
            "status": "DONE",
        },
        "debugging": {
            "title": "Debugging Tools",
            "priority": "LOW",
            "labels": ["debugging"],
            "status": "TODO",
        },
    }

    for key, payload in task_payloads.items():
        response = client.post(
            "/api/v1/tasks",
            json={
                "project_id": project_id,
                **payload,
            },
        )

        assert response.status_code == 200, response.text

        tasks[key] = response.json()

    return {
        "project_id": project_id,
        "user_id": user_id,
        "tasks": tasks,
    }

@pytest.mark.parametrize(
    "params, expected_keys",
    [
        # No filters
        (
            {},
            {
                "login",
                "navbar",
                "database",
                "docs",
                "completed",
                "debugging",
            },
        ),

        # Priority filters
        (
            {"priority": "HIGH"},
            {"login", "database", "completed"},
        ),
        (
            {"priority": "MEDIUM"},
            {"navbar"},
        ),
        (
            {"priority": "LOW"},
            {"docs", "debugging"},
        ),

        # Assignee filters
        (
            {"assignee": "me"},
            {"login", "database"},
        ),
        (
            {"assignee": "unassigned"},
            {"navbar", "docs", "completed", "debugging"},
        ),

        # Exact label matching
        (
            {"labels": "backend"},
            {"login", "database"},
        ),
        (
            {"labels": "bug"},
            {"navbar", "completed"},
        ),

        # Multiple labels use OR matching
        (
            {"labels": ["backend", "docs"]},
            {"login", "database", "docs"},
        ),

        # Due date filters
        (
            {"due_date": "overdue"},
            {"login"},
        ),
        (
            {"due_date": "today"},
            {"navbar", "database"},
        ),
        (
            {"due_date": "upcoming"},
            {"docs"},
        ),

        # Combined filters use AND matching
        (
            {
                "priority": "HIGH",
                "assignee": "me",
            },
            {"login", "database"},
        ),
        (
            {
                "priority": "HIGH",
                "assignee": "me",
                "labels": "backend",
                "due_date": "today",
            },
            {"database"},
        ),

        # No matching results
        (
            {
                "priority": "LOW",
                "assignee": "me",
            },
            set(),
        ),
    ],
)
def test_filters(
    authenticated_client,
    filter_test_data,
    params,
    expected_keys,
):
    client = authenticated_client

    project_id = filter_test_data["project_id"]
    tasks = filter_test_data["tasks"]

    expected_ids = {
        tasks[key]["id"]
        for key in expected_keys
    }

    # Test paginated project endpoint.
    response = client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params=params,
    )

    assert response.status_code == 200, response.text

    actual_ids = {
        task["id"]
        for task in response.json()["items"]
    }

    assert actual_ids == expected_ids

    # Test global task endpoint with the same filters.
    response = client.get(
        "/api/v1/tasks",
        params={
            "project_id": project_id,
            **params,
        },
    )

    assert response.status_code == 200, response.text

    actual_ids = {
        task["id"]
        for task in response.json()
    }

    assert actual_ids == expected_ids

def test_filters_with_pagination(
    authenticated_client,
    filter_test_data,
):
    client = authenticated_client

    project_id = filter_test_data["project_id"]
    tasks = filter_test_data["tasks"]

    expected_ids = {
        tasks["login"]["id"],
        tasks["database"]["id"],
        tasks["completed"]["id"],
    }

    received_ids = []
    cursor = None

    for _ in range(4):
        params = {
            "priority": "HIGH",
            "limit": 1,
        }

        if cursor:
            params["cursor"] = cursor

        response = client.get(
            f"/api/v1/projects/{project_id}/tasks",
            params=params,
        )

        assert response.status_code == 200

        data = response.json()

        assert len(data["items"]) <= 1

        for task in data["items"]:
            assert task["priority"] == "HIGH"
            received_ids.append(task["id"])

        if not data["has_more"]:
            assert data["next_cursor"] is None
            break

        assert data["next_cursor"] is not None
        assert data["next_cursor"] != cursor

        cursor = data["next_cursor"]

    else:
        pytest.fail("Pagination did not terminate")

    assert set(received_ids) == expected_ids
    assert len(received_ids) == len(expected_ids)

@pytest.mark.parametrize(
    "params",
    [
        {"priority": "URGENT"},
        {"due_date": "invalid"},
    ],
)
def test_filters_invalid_parameters(
    authenticated_client,
    filter_test_data,
    params,
):
    project_id = filter_test_data["project_id"]

    response = authenticated_client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params=params,
    )

    assert response.status_code == 422

def test_filters_exclude_deleted_tasks(
    authenticated_client,
    filter_test_data,
):
    client = authenticated_client

    project_id = filter_test_data["project_id"]
    tasks = filter_test_data["tasks"]

    task_id = tasks["login"]["id"]

    response = client.delete(
        f"/api/v1/tasks/{task_id}"
    )

    assert response.status_code == 204

    response = client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params={"priority": "HIGH"},
    )

    assert response.status_code == 200

    returned_ids = {
        task["id"]
        for task in response.json()["items"]
    }

    assert task_id not in returned_ids

    assert returned_ids == {
        tasks["database"]["id"],
        tasks["completed"]["id"],
    }

def test_filters_specific_assignee(
    authenticated_client,
    filter_test_data,
):
    client = authenticated_client

    project_id = filter_test_data["project_id"]
    user_id = filter_test_data["user_id"]
    tasks = filter_test_data["tasks"]

    response = client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params={"assignee": user_id},
    )

    assert response.status_code == 200

    returned_ids = {
        task["id"]
        for task in response.json()["items"]
    }

    assert returned_ids == {
        tasks["login"]["id"],
        tasks["database"]["id"],
    }

def test_filters_options(
    authenticated_client,
    filter_test_data,
):
    client = authenticated_client

    response = client.get(
        "/api/v1/tasks/filter-options"
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["current_user_id"] == (
        filter_test_data["user_id"]
    )

    assert any(
        assignee["id"] == filter_test_data["user_id"]
        for assignee in data["assignees"]
    )

    assert set(data["labels"]) == {
        "backend",
        "auth",
        "frontend",
        "bug",
        "docs",
        "debugging",
    }


def test_filters_options_exclude_deleted_labels(
    authenticated_client,
    filter_test_data,
):
    client = authenticated_client

    task_id = filter_test_data["tasks"]["login"]["id"]

    deleted = client.delete(
        f"/api/v1/tasks/{task_id}"
    )

    assert deleted.status_code == 204

    response = client.get(
        "/api/v1/tasks/filter-options",
        params={
            "project_id": filter_test_data["project_id"],
        },
    )

    assert response.status_code == 200, response.text

    labels = response.json()["labels"]

    # Only the deleted task contained the auth label.
    assert "auth" not in labels

    # Another active task still contains backend.
    assert "backend" in labels


def test_filters_options_requires_authentication(
    authenticated_client,
):
    client = authenticated_client

    client.headers.pop("Authorization", None)
    client.cookies.clear()

    response = client.get(
        "/api/v1/tasks/filter-options"
    )

    assert response.status_code == 401


def test_filters_options_rejects_inaccessible_project(
    authenticated_client,
):
    response = authenticated_client.get(
        "/api/v1/tasks/filter-options",
        params={"project_id": str(uuid4())},
    )

    assert response.status_code in (403, 404)