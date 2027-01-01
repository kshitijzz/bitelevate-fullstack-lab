
import pytest

from fastapi.testclient import TestClient

from app.main import app

from app.models import (
    User,
    Workspace,
    Project,
    ProjectMember,
    ProjectRole,
    SprintReport,
    ReportFormat,
    ReportStatus,
)


@pytest.fixture
def job_factory(
    authenticated_client,
    regression_db,
):
    """Create a report job with configurable access."""

    def create_job(
        report_status=ReportStatus.PENDING,
        progress_pct=0,
        role=ProjectRole.ADMIN,
    ):

        with regression_db() as db:

            user = (
                db.query(User)
                .filter(
                    User.email == "regression@example.com"
                )
                .one()
            )

            workspace = Workspace(
                name="Job Test Workspace",
                slug="job-test-workspace",
            )

            db.add(workspace)
            db.flush()

            project = Project(
                name="Job Test Project",
                description="Report polling tests",
                client_name="Test Client",
                workspace_id=workspace.id,
            )

            db.add(project)
            db.flush()

            if role is not None:

                membership = ProjectMember(
                    project_id=project.id,
                    user_id=user.id,
                    role=role,
                )

                db.add(membership)

            report = SprintReport(
                project_id=project.id,
                requested_by=user.id,
                format=ReportFormat.CSV,
                status=report_status,
                progress_pct=progress_pct,
            )

            db.add(report)
            db.commit()
            db.refresh(report)

            return report.id

    return create_job


# ============================================================
# Job lifecycle tests
# ============================================================

@pytest.mark.parametrize(
    "report_status,progress_pct",
    [
        (ReportStatus.PENDING, 0),
        (ReportStatus.PROCESSING, 10),
        (ReportStatus.PROCESSING, 50),
        (ReportStatus.PROCESSING, 85),
        (ReportStatus.COMPLETED, 100),
        (ReportStatus.FAILED, 50),
    ],
)
def test_job_status_lifecycle(
    authenticated_client,
    job_factory,
    report_status,
    progress_pct,
):

    job_id = job_factory(
        report_status=report_status,
        progress_pct=progress_pct,
    )

    response = authenticated_client.get(
        f"/api/v1/jobs/{job_id}/status"
    )

    assert response.status_code == 200

    assert response.json() == {
        "status": report_status.value,
        "progress_pct": progress_pct,
    }


# ============================================================
# Authorization tests
# ============================================================

@pytest.mark.parametrize(
    "role",
    [
        ProjectRole.ADMIN,
        ProjectRole.PROJECT_MANAGER,
    ],
)
def test_authorized_roles_can_poll_job(
    authenticated_client,
    job_factory,
    role,
):

    job_id = job_factory(role=role)

    response = authenticated_client.get(
        f"/api/v1/jobs/{job_id}/status"
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "role",
    [
        ProjectRole.MEMBER,
        ProjectRole.VIEWER,
        None,
    ],
)
def test_unauthorized_roles_cannot_poll_job(
    authenticated_client,
    job_factory,
    role,
):

    job_id = job_factory(role=role)

    response = authenticated_client.get(
        f"/api/v1/jobs/{job_id}/status"
    )

    assert response.status_code == 403


def test_job_status_requires_authentication(
    job_factory,
):

    job_id = job_factory()

    with TestClient(
        app,
        base_url="https://testserver",
    ) as client:

        response = client.get(
            f"/api/v1/jobs/{job_id}/status"
        )

    assert response.status_code == 401


def test_unknown_job_returns_not_found(
    authenticated_client,
):

    response = authenticated_client.get(
        "/api/v1/jobs/nonexistent-job/status"
    )

    assert response.status_code == 404


# ============================================================
# Response caching protection
# ============================================================

def test_job_status_prevents_caching(
    authenticated_client,
    job_factory,
):

    job_id = job_factory()

    response = authenticated_client.get(
        f"/api/v1/jobs/{job_id}/status"
    )

    assert response.status_code == 200

    assert (
        "no-store"
        in response.headers["Cache-Control"]
    )

    assert (
        "private"
        in response.headers["Cache-Control"]
    )

    assert (
        response.headers["X-Content-Type-Options"]
        == "nosniff"
    )


# ============================================================
# Verify polling reads updated database progress
# ============================================================

def test_job_polling_returns_latest_progress(
    authenticated_client,
    regression_db,
    job_factory,
):

    job_id = job_factory()

    endpoint = f"/api/v1/jobs/{job_id}/status"

    initial = authenticated_client.get(endpoint)

    assert initial.status_code == 200
    assert initial.json()["progress_pct"] == 0

    for progress in (10, 50, 85, 100):

        with regression_db() as db:

            report = db.get(
                SprintReport,
                job_id,
            )

            report.progress_pct = progress

            report.status = (
                ReportStatus.COMPLETED
                if progress == 100
                else ReportStatus.PROCESSING
            )

            db.commit()

        response = authenticated_client.get(
            endpoint
        )

        assert response.status_code == 200

        assert (
            response.json()["progress_pct"]
            == progress
        )

        assert response.json()["status"] == (
            "COMPLETED"
            if progress == 100
            else "PROCESSING"
        )
