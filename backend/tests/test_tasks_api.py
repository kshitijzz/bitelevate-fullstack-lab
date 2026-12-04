from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


def test_soft_delete():
    with TestClient(app) as client:
        workspace = client.post(
            "/api/v1/workspaces",
            json={
                "name": "Soft Delete Test Workspace",
                "slug": f"soft-delete-{uuid4().hex}",
            },
        )
        assert workspace.status_code == 200, workspace.text

        project = client.post(
            "/api/v1/projects",
            json={
                "name": "Soft Delete Test Project",
                "client_name": "Test Client",
                "workspace_id": workspace.json()["id"],
            },
        )
        assert project.status_code == 200, project.text
        project_id = project.json()["id"]

        task = client.post(
            "/api/v1/tasks",
            json={
                "title": "Restore this task",
                "status": "IN_PROGRESS",
                "project_id": project_id,
            },
        )
        assert task.status_code == 200, task.text
        task_id = task.json()["id"]
        task_url = f"/api/v1/tasks/{task_id}"
        project_tasks_url = f"/api/v1/projects/{project_id}/tasks"

        subtask = client.post(
            f"{task_url}/subtasks",
            json={"title": "Keep this checklist item"},
        )
        assert subtask.status_code == 200, subtask.text

        deleted = client.delete(task_url)
        assert deleted.status_code == 204, deleted.text

        tasks = client.get("/api/v1/tasks", params={"project_id": project_id})
        assert tasks.status_code == 200, tasks.text
        assert tasks.json() == []

        page = client.get(project_tasks_url)
        assert page.status_code == 200, page.text
        assert page.json()["items"] == []

        restored = client.post(f"{task_url}/restore")
        assert restored.status_code == 200, restored.text
        restored_task = restored.json()
        assert restored_task["id"] == task_id
        assert restored_task["status"] == "IN_PROGRESS"
        assert restored_task["subtasks"] == [subtask.json()]

        tasks = client.get("/api/v1/tasks", params={"project_id": project_id})
        assert tasks.status_code == 200, tasks.text
        assert [item["id"] for item in tasks.json()] == [task_id]

        page = client.get(project_tasks_url)
        assert page.status_code == 200, page.text
        assert [item["id"] for item in page.json()["items"]] == [task_id]