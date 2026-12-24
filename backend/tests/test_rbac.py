import uuid

import pytest

from app.models import Project, ProjectMember, ProjectRole, Task, User


@pytest.fixture
def rbac_project(authenticated_client, regression_db):
    client = authenticated_client

    # Create a workspace
    workspace_response = client.post(
        "/api/v1/workspaces",
        json={
            "name": "RBAC Test Workspace",
            "slug": f"rbac-{uuid.uuid4().hex[:8]}",
        },
    )

    assert workspace_response.status_code == 200, (
        workspace_response.text
    )

    workspace_id = workspace_response.json()["id"]

    # Create a project
    project_response = client.post(
        "/api/v1/projects",
        json={
            "name": "RBAC Test Project",
            "client_name": "Test Client",
            "description": "Testing role-based permissions",
            "workspace_id": workspace_id,
        },
    )

    assert project_response.status_code == 200, (
        project_response.text
    )

    project = project_response.json()

    # Project creator should automatically become ADMIN
    assert project["role"] == "ADMIN"

    # Create a task while the user is ADMIN
    task_response = client.post(
        "/api/v1/tasks",
        json={
            "title": "RBAC Test Task",
            "project_id": project["id"],
            "status": "TODO",
            "priority": "MEDIUM",
        },
    )

    assert task_response.status_code == 200, (
        task_response.text
    )

    return {
        "project_id": project["id"],
        "workspace_id": workspace_id,
        "task_id": task_response.json()["id"],
    }


def set_project_role(regression_db, project_id, role):
    """Change the authenticated test user's project role."""

    with regression_db() as db:
        user = db.query(User).filter(
            User.email == "regression@example.com"
        ).one()

        membership = db.query(ProjectMember).filter(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user.id,
        ).one()

        membership.role = role
        db.commit()


# --------------------------------------------------
# Project creator permissions
# --------------------------------------------------

def test_project_creator_is_admin(
    authenticated_client,
    regression_db,
    rbac_project,
):
    project_id = rbac_project["project_id"]

    with regression_db() as db:
        membership = db.query(ProjectMember).filter(
            ProjectMember.project_id == project_id
        ).one()

        assert membership.role == ProjectRole.ADMIN.value


# --------------------------------------------------
# Project deletion permissions
# --------------------------------------------------

@pytest.mark.parametrize(
    "role, expected_status",
    [
        ("ADMIN", 204),
        ("PROJECT_MANAGER", 204),
        ("MEMBER", 403),
        ("VIEWER", 403),
    ],
)
def test_project_delete_permissions(
    authenticated_client,
    regression_db,
    rbac_project,
    role,
    expected_status,
):
    project_id = rbac_project["project_id"]

    set_project_role(
        regression_db,
        project_id,
        role,
    )

    response = authenticated_client.delete(
        f"/api/v1/projects/{project_id}"
    )

    assert response.status_code == expected_status, (
        response.text
    )

    # Verify that forbidden requests do not delete data
    with regression_db() as db:
        project = db.get(Project, project_id)

        if expected_status == 204:
            assert project is None

            task = db.get(
                Task,
                rbac_project["task_id"],
            )

            assert task is None

            membership = db.query(ProjectMember).filter(
                ProjectMember.project_id == project_id
            ).first()

            assert membership is None

        else:
            assert project is not None

            task = db.get(
                Task,
                rbac_project["task_id"],
            )

            assert task is not None


# --------------------------------------------------
# Task movement permissions
# --------------------------------------------------

@pytest.mark.parametrize(
    "role, expected_status",
    [
        ("ADMIN", 200),
        ("PROJECT_MANAGER", 200),
        ("MEMBER", 200),
        ("VIEWER", 403),
    ],
)
def test_task_update_permissions(
    authenticated_client,
    regression_db,
    rbac_project,
    role,
    expected_status,
):
    set_project_role(
        regression_db,
        rbac_project["project_id"],
        role,
    )

    task_id = rbac_project["task_id"]

    response = authenticated_client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"status": "IN_PROGRESS"},
    )

    assert response.status_code == expected_status, (
        response.text
    )

    with regression_db() as db:
        task = db.get(Task, task_id)

        if expected_status == 200:
            assert task.status == "IN_PROGRESS"
        else:
            assert task.status == "TODO"


# --------------------------------------------------
# Read permissions
# --------------------------------------------------

@pytest.mark.parametrize(
    "role",
    [
        "ADMIN",
        "PROJECT_MANAGER",
        "MEMBER",
        "VIEWER",
    ],
)
def test_all_roles_can_read_project_tasks(
    authenticated_client,
    regression_db,
    rbac_project,
    role,
):
    project_id = rbac_project["project_id"]

    set_project_role(
        regression_db,
        project_id,
        role,
    )

    response = authenticated_client.get(
        f"/api/v1/projects/{project_id}/tasks"
    )

    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 1


# --------------------------------------------------
# Viewer write restrictions
# --------------------------------------------------

def test_viewer_cannot_create_task(
    authenticated_client,
    regression_db,
    rbac_project,
):
    project_id = rbac_project["project_id"]

    set_project_role(
        regression_db,
        project_id,
        "VIEWER",
    )

    response = authenticated_client.post(
        "/api/v1/tasks",
        json={
            "title": "Unauthorized Task",
            "project_id": project_id,
            "status": "TODO",
            "priority": "MEDIUM",
        },
    )

    assert response.status_code == 403, response.text


def test_viewer_cannot_delete_task(
    authenticated_client,
    regression_db,
    rbac_project,
):
    set_project_role(
        regression_db,
        rbac_project["project_id"],
        "VIEWER",
    )

    task_id = rbac_project["task_id"]

    response = authenticated_client.delete(
        f"/api/v1/tasks/{task_id}"
    )

    assert response.status_code == 403, response.text

    with regression_db() as db:
        task = db.get(Task, task_id)

        assert task.deleted_at is None


def test_viewer_cannot_create_subtask(
    authenticated_client,
    regression_db,
    rbac_project,
):
    set_project_role(
        regression_db,
        rbac_project["project_id"],
        "VIEWER",
    )

    task_id = rbac_project["task_id"]

    response = authenticated_client.post(
        f"/api/v1/tasks/{task_id}/subtasks",
        json={"title": "Unauthorized Subtask"},
    )

    assert response.status_code == 403, response.text


# --------------------------------------------------
# Cross-project isolation
# --------------------------------------------------

def test_admin_cannot_access_unrelated_project(
    authenticated_client,
    regression_db,
    rbac_project,
):
    # Create another project without assigning membership
    with regression_db() as db:
        other_project = Project(
            name="Restricted Project",
            client_name="Restricted Client",
            description="Project isolation test",
            workspace_id=rbac_project["workspace_id"],
        )

        db.add(other_project)
        db.flush()

        other_project_id = other_project.id

        other_task = Task(
            title="Restricted Task",
            project_id=other_project_id,
            status="TODO",
        )

        db.add(other_task)
        db.flush()

        other_task_id = other_task.id

        db.commit()

    # ADMIN in one project must not imply ADMIN everywhere
    response = authenticated_client.delete(
        f"/api/v1/projects/{other_project_id}"
    )

    assert response.status_code == 403, response.text

    response = authenticated_client.get(
        f"/api/v1/projects/{other_project_id}/tasks"
    )

    assert response.status_code == 403, response.text

    response = authenticated_client.patch(
        f"/api/v1/tasks/{other_task_id}",
        json={"status": "DONE"},
    )

    assert response.status_code == 403, response.text

    # Verify unrelated projects are excluded from project list
    response = authenticated_client.get(
        "/api/v1/projects"
    )

    assert response.status_code == 200

    project_ids = [
        project["id"]
        for project in response.json()
    ]

    assert rbac_project["project_id"] in project_ids
    assert other_project_id not in project_ids

    # Verify unrelated tasks are excluded from task list
    response = authenticated_client.get(
        "/api/v1/tasks"
    )

    assert response.status_code == 200

    task_ids = [
        task["id"]
        for task in response.json()
    ]

    assert rbac_project["task_id"] in task_ids
    assert other_task_id not in task_ids


# --------------------------------------------------
# Authentication requirement
# --------------------------------------------------

def test_unauthenticated_user_cannot_delete_project(
    authenticated_client,
    rbac_project,
):
    authenticated_client.headers.pop(
        "Authorization",
        None,
    )

    response = authenticated_client.delete(
        f"/api/v1/projects/{rbac_project['project_id']}"
    )

    assert response.status_code == 401, response.text


# --------------------------------------------------
# Project role returned to frontend
# --------------------------------------------------

@pytest.mark.parametrize(
    "role",
    [
        "ADMIN",
        "PROJECT_MANAGER",
        "MEMBER",
        "VIEWER",
    ],
)
def test_project_response_contains_correct_role(
    authenticated_client,
    regression_db,
    rbac_project,
    role,
):
    project_id = rbac_project["project_id"]

    set_project_role(
        regression_db,
        project_id,
        role,
    )

    response = authenticated_client.get(
        "/api/v1/projects"
    )

    assert response.status_code == 200

    project = next(
        item
        for item in response.json()
        if item["id"] == project_id
    )

    assert project["role"] == role