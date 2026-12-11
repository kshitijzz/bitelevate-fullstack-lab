import time
import uuid
import statistics
from app.models import (
    Workspace,
    Project,
    Task,
    TaskStatus,
    User,
    ProjectMember,
    ProjectRole,
)


def create_test_project(regression_db):
    with regression_db() as db:

        # Retrieve the authenticated regression test user
        user = (
            db.query(User)
            .filter(User.email == "regression@example.com")
            .one()
        )

        workspace = Workspace(
            name="Pagination Test Workspace",
            slug=f"pagination-{uuid.uuid4().hex[:8]}",
        )

        db.add(workspace)
        db.flush()

        project = Project(
            name="Pagination Test Project",
            client_name="Test Client",
            description="Testing cursor pagination",
            workspace_id=workspace.id,
        )

        db.add(project)
        db.flush()

        # Assign project membership for RBAC
        membership = ProjectMember(
            project_id=project.id,
            user_id=user.id,
            role=ProjectRole.ADMIN.value,
        )

        db.add(membership)
        db.commit()

        return project.id


def seed_tasks(regression_db, project_id, count):
    with regression_db() as db:
        db.add_all([
            Task(
                id=str(uuid.uuid4()),
                title=f"Test Task {i}",
                status=TaskStatus.TODO,
                project_id=project_id,
            )
            for i in range(count)
        ])

        db.commit()


def test_cursor_pagination(
    authenticated_client,
    regression_db,
):
    client = authenticated_client

    project_id = create_test_project(regression_db)

    seed_tasks(regression_db, project_id, 45)

    url = f"/api/v1/projects/{project_id}/tasks"

    # First page
    first = client.get(url, params={"limit": 20})

    assert first.status_code == 200, first.text

    a = first.json()

    assert len(a["items"]) == 20
    assert a["has_more"] is True
    assert a["next_cursor"] is not None

    # Second page
    second = client.get(
        url,
        params={
            "cursor": a["next_cursor"],
            "limit": 20,
        },
    )

    assert second.status_code == 200, second.text

    b = second.json()

    assert len(b["items"]) == 20
    assert b["has_more"] is True

    # Third page
    third = client.get(
        url,
        params={
            "cursor": b["next_cursor"],
            "limit": 20,
        },
    )

    assert third.status_code == 200, third.text

    c = third.json()

    assert len(c["items"]) == 5
    assert c["has_more"] is False
    assert c["next_cursor"] is None

    # Ensure no missing or duplicate tasks
    ids = [
        task["id"]
        for page in (a, b, c)
        for task in page["items"]
    ]

    assert len(ids) == 45
    assert len(set(ids)) == 45


def test_pagination_performance_5000_tasks(
    authenticated_client,
    regression_db,
):
    project_id = create_test_project(regression_db)

    seed_tasks(regression_db, project_id, 5000)

    url = f"/api/v1/projects/{project_id}/tasks"
    params = {"limit": 20}

    # Measure first-request latency
    start = time.perf_counter()

    response = authenticated_client.get(
        url,
        params=params,
    )

    first_request = time.perf_counter() - start

    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 20

    # Warm-up requests
    for _ in range(3):
        response = authenticated_client.get(
            url,
            params=params,
        )

        assert response.status_code == 200
        assert len(response.json()["items"]) == 20

    # Measure steady-state performance
    durations = []

    for _ in range(10):
        start = time.perf_counter()

        response = authenticated_client.get(
            url,
            params=params,
        )

        elapsed = time.perf_counter() - start

        assert response.status_code == 200
        assert len(response.json()["items"]) == 20

        durations.append(elapsed)

    median = statistics.median(durations)
    average = statistics.mean(durations)

    print(f"\nFirst request: {first_request * 1000:.2f} ms")
    print(f"Average latency: {average * 1000:.2f} ms")
    print(f"Median latency: {median * 1000:.2f} ms")
    print(f"Minimum latency: {min(durations) * 1000:.2f} ms")
    print(f"Maximum latency: {max(durations) * 1000:.2f} ms")

    assert median < 0.01, (
        f"Expected median under 10 ms, "
        f"got {median * 1000:.2f} ms"
    )