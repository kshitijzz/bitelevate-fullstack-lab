import threading
import uuid

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.orm import Session as SQLAlchemySession

from app.models import Task, TaskStatus


@pytest.fixture
def task_id(authenticated_client):
    client = authenticated_client

    # Create an isolated test workspace.
    workspace = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Bug Test Workspace",
            "slug": f"bug-test-{uuid.uuid4().hex[:8]}"
        }
    )

    assert workspace.status_code == 200, workspace.text

    # Create a test project.
    project = client.post(
        "/api/v1/projects",
        json={
            "name": "Bug Test Project",
            "client_name": "Test Client",
            "workspace_id": workspace.json()["id"]
        }
    )

    assert project.status_code == 200, project.text

    # Create a test task.
    task = client.post(
        "/api/v1/tasks",
        json={
            "title": "Test Task Status Updates",
            "status": "TODO",
            "project_id": project.json()["id"]
        }
    )

    assert task.status_code == 200, task.text

    return task.json()["id"]


def test_disappearing_task_bug(
    authenticated_client,
    task_id
):
    client = authenticated_client

    response = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={
            "status": "in_progress"
        }
    )

    print("Status Code:", response.status_code)
    print("Response:", response.json())

    assert response.status_code == 200
    assert response.json()["status"] == "IN_PROGRESS"


def test_rapid_status_updates_concurrency(
    monkeypatch,
    authenticated_client,
    task_id
):
    client = authenticated_client

    # Reset the initial task status.
    reset_response = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"status": "TODO"}
    )

    assert reset_response.status_code == 200

    first_request_delayed = threading.Event()
    second_request_completed = threading.Event()

    original_commit = SQLAlchemySession.commit

    def delayed_commit(session):

        dirty_tasks = [
            obj for obj in session.dirty
            if isinstance(obj, Task)
            and obj.id == task_id
        ]

        is_first_request = any(
            obj.status == TaskStatus.IN_PROGRESS
            for obj in dirty_tasks
        )

        is_second_request = any(
            obj.status == TaskStatus.DONE
            for obj in dirty_tasks
        )

        if is_first_request:
            # Pause the older request before committing.
            first_request_delayed.set()

            assert second_request_completed.wait(
                timeout=5
            )

        result = original_commit(session)

        if is_second_request:
            # The newer request has committed.
            second_request_completed.set()

        return result

    monkeypatch.setattr(
        SQLAlchemySession,
        "commit",
        delayed_commit
    )

    def move_to_in_progress():
        return client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"status": "IN_PROGRESS"}
        )

    def move_to_done():
        return client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"status": "DONE"}
        )

    with ThreadPoolExecutor(max_workers=2) as executor:

        first_future = executor.submit(
            move_to_in_progress
        )

        assert first_request_delayed.wait(timeout=5)

        second_future = executor.submit(
            move_to_done
        )

        second_response = second_future.result(
            timeout=10
        )

        first_response = first_future.result(
            timeout=10
        )

    print("First response:", first_response.json())
    print("Second response:", second_response.json())

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    # Verify the final database state.
    final_response = client.get("/api/v1/tasks")

    assert final_response.status_code == 200

    final_task = next(
        task for task in final_response.json()
        if task["id"] == task_id
    )

    print("Final task status:", final_task["status"])

    # Reproduce the existing stale-write race condition.
    assert final_task["status"] == "IN_PROGRESS"