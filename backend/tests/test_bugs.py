import asyncio
import threading
import uuid

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core.websockets import manager


@pytest.fixture
def task_id(authenticated_client):
    client = authenticated_client

    # Create an isolated test workspace.
    workspace = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Bug Test Workspace",
            "slug": f"bug-test-{uuid.uuid4().hex[:8]}",
        },
    )

    assert workspace.status_code == 200, workspace.text

    # Create a test project.
    project = client.post(
        "/api/v1/projects",
        json={
            "name": "Bug Test Project",
            "client_name": "Test Client",
            "workspace_id": workspace.json()["id"],
        },
    )

    assert project.status_code == 200, project.text

    # Create a test task.
    task = client.post(
        "/api/v1/tasks",
        json={
            "title": "Test Task Status Updates",
            "status": "TODO",
            "project_id": project.json()["id"],
        },
    )

    assert task.status_code == 200, task.text

    return task.json()["id"]


def test_disappearing_task_bug(
    authenticated_client,
    task_id,
):
    client = authenticated_client

    response = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={
            "status": "in_progress",
        },
    )

    print("Status Code:", response.status_code)
    print("Response:", response.json())

    assert response.status_code == 200
    assert response.json()["status"] == "IN_PROGRESS"


def test_rapid_status_updates_concurrency(
    monkeypatch,
    authenticated_client,
    task_id,
):
    client = authenticated_client

    # Reset the initial task status.
    reset_response = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"status": "TODO"},
    )

    assert reset_response.status_code == 200

    first_request_delayed = threading.Event()
    release_first_request = threading.Event()
    delay_completed = threading.Event()

    original_broadcast = manager.broadcast_to_project

    async def delayed_broadcast(project_id, event):

        # Preserve normal WebSocket broadcasting.
        await original_broadcast(
            project_id=project_id,
            event=event,
        )

        # Delay the older response after its transaction
        # has committed and its event has been broadcast.
        if (
            event.get("type") == "TASK_MOVED"
            and event.get("task_id") == task_id
            and event.get("new_status") == "IN_PROGRESS"
        ):
            first_request_delayed.set()

            released = await asyncio.to_thread(
                release_first_request.wait,
                10,
            )

            if released:
                delay_completed.set()

    monkeypatch.setattr(
        manager,
        "broadcast_to_project",
        delayed_broadcast,
    )

    def move_to_in_progress():
        return client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"status": "IN_PROGRESS"},
        )

    def move_to_done():
        return client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"status": "DONE"},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:

        first_future = executor.submit(
            move_to_in_progress
        )

        try:
            assert first_request_delayed.wait(timeout=5), (
                "First request did not reach the "
                "post-commit broadcast stage"
            )

            assert not first_future.done()

            # Send a newer update while the older
            # request is still waiting to respond.
            second_future = executor.submit(
                move_to_done
            )

            second_response = second_future.result(
                timeout=10
            )

            assert second_response.status_code == 200
            assert second_response.json()["status"] == "DONE"

            # The newer response must arrive first.
            assert not first_future.done()

        finally:
            release_first_request.set()

        first_response = first_future.result(
            timeout=10
        )

    assert delay_completed.is_set()

    print("First response:", first_response.json())
    print("Second response:", second_response.json())

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    assert first_response.json()["status"] == "IN_PROGRESS"
    assert second_response.json()["status"] == "DONE"

    # Verify the final database state.
    final_response = client.get("/api/v1/tasks")

    assert final_response.status_code == 200

    final_task = next(
        task
        for task in final_response.json()
        if task["id"] == task_id
    )

    print("Final task status:", final_task["status"])

    # A delayed older response must not overwrite
    # the newer committed database state.
    assert final_task["status"] == "DONE"