
import time
import uuid

from app.main import app, SessionLocal
from app.models import Workspace, Project, Task, TaskStatus
from fastapi.testclient import TestClient

client = TestClient(app)


def create_test_project():
    """Create a unique project for pagination tests."""
    with SessionLocal() as db:
        workspace = Workspace(
            name="Pagination Test Workspace",
            slug=f"pagination-{uuid.uuid4().hex[:8]}"
        )
        db.add(workspace)
        db.flush()

        project = Project(
            name="Pagination Test Project",
            client_name="Test Client",
            description="Testing cursor pagination",
            workspace_id=workspace.id
        )
        db.add(project)
        db.commit()

        return project.id


def seed_tasks(project_id, count):
    """Insert tasks directly into the database."""
    with SessionLocal() as db:
        tasks = [
            Task(
                id=str(uuid.uuid4()),
                title=f"Test Task {i}",
                status=TaskStatus.TODO,
                project_id=project_id
            )
            for i in range(count)
        ]

        db.add_all(tasks)
        db.commit()


def test_cursor_pagination():
    project_id = create_test_project()
    seed_tasks(project_id, 45)

    # Fetch first page.
    first = client.get(
        f"/api/v1/projects/{project_id}/tasks?limit=20"
    )

    assert first.status_code == 200

    first_data = first.json()

    assert len(first_data["items"]) == 20
    assert first_data["has_more"] is True
    assert first_data["next_cursor"] is not None

    # Fetch second page.
    second = client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params={
            "cursor": first_data["next_cursor"],
            "limit": 20
        }
    )

    assert second.status_code == 200

    second_data = second.json()

    assert len(second_data["items"]) == 20
    assert second_data["has_more"] is True

    # Fetch final page.
    third = client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params={
            "cursor": second_data["next_cursor"],
            "limit": 20
        }
    )

    assert third.status_code == 200

    third_data = third.json()

    assert len(third_data["items"]) == 5
    assert third_data["has_more"] is False
    assert third_data["next_cursor"] is None

    # Verify there are no duplicate tasks.
    all_ids = (
        [task["id"] for task in first_data["items"]]
        + [task["id"] for task in second_data["items"]]
        + [task["id"] for task in third_data["items"]]
    )

    assert len(all_ids) == 45
    assert len(set(all_ids)) == 45


def test_pagination_performance_5000_tasks():
    project_id = create_test_project()
    seed_tasks(project_id, 5000)

    start = time.perf_counter()

    response = client.get(
        f"/api/v1/projects/{project_id}/tasks",
        params={"limit": 20}
    )

    elapsed = time.perf_counter() - start

    assert response.status_code == 200
    assert len(response.json()["items"]) == 20

    print(f"\nPagination request time: {elapsed * 1000:.2f} ms")

    assert elapsed < 0.01, (
        f"Expected under 10 ms, got {elapsed * 1000:.2f} ms"
    )
