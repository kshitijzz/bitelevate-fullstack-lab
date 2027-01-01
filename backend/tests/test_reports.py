import csv
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    Workspace,
    Project,
    Task,
    TaskStatus,
    AuditLog,
    SprintReport,
    ReportFormat,
    ReportStatus,
)

from app.services.report_generator import (
    CSV_TASK_HEADERS,
    calculate_sprint_metrics,
    generate_sprint_csv,
    generate_sprint_pdf,
    get_completion_timestamps,
    sanitize_csv_value,
)

from app.services.report_storage import (
    generate_report_download_token,
    verify_report_download_token,
    hash_download_token,
    store_generated_report,
)

from app.services.report_service import process_sprint_report


# ---------------------------------------------------------
# Fixed timestamps for deterministic metric tests
# ---------------------------------------------------------

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------
# Isolated test database
# ---------------------------------------------------------

@pytest.fixture
def report_db():
    engine = create_engine("sqlite:///:memory:")

    Base.metadata.create_all(engine)

    TestSession = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
    )

    db = TestSession()

    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def report_project(report_db):
    workspace = Workspace(
        name="Report Test Workspace",
        slug="report-test-workspace",
    )

    report_db.add(workspace)
    report_db.flush()

    project = Project(
        name="Report Test Project",
        description="Synthetic sprint report test project",
        client_name="Test Client",
        workspace_id=workspace.id,
    )

    report_db.add(project)
    report_db.commit()
    report_db.refresh(project)

    return project


@pytest.fixture
def populated_project(report_db, report_project):
    now = datetime.now(timezone.utc)

    task = Task(
        title="Implement authentication",
        status=TaskStatus.DONE,
        priority="HIGH",
        project_id=report_project.id,
        created_at=now - timedelta(days=4),
    )

    report_db.add(task)
    report_db.flush()

    created_log = AuditLog(
        action="TASK_CREATED",
        entity_type="TASK",
        entity_id=task.id,
        entity_name=task.title,
        project_id=report_project.id,
        actor_name="Test User",
        old_value=None,
        new_value={"status": "TODO"},
        timestamp=now - timedelta(days=4),
    )

    completed_log = AuditLog(
        action="TASK_MOVED",
        entity_type="TASK",
        entity_id=task.id,
        entity_name=task.title,
        project_id=report_project.id,
        actor_name="Test User",
        old_value={"status": "TODO"},
        new_value={"status": "DONE"},
        timestamp=now - timedelta(days=2),
    )

    report_db.add_all([created_log, completed_log])
    report_db.commit()

    return report_project


def make_task(
    task_id,
    status,
    created_days_ago=5,
    due_date=None,
    deleted_at=None,
):
    return Task(
        id=task_id,
        title=f"Task {task_id}",
        status=status,
        priority="MEDIUM",
        project_id="test-project",
        created_at=NOW - timedelta(days=created_days_ago),
        due_date=due_date,
        deleted_at=deleted_at,
    )


# ---------------------------------------------------------
# Metric calculation tests
# ---------------------------------------------------------

def test_sprint_metric_calculations():
    tasks = [
        make_task("1", TaskStatus.DONE),
        make_task("2", TaskStatus.DONE),
        make_task(
            "3",
            TaskStatus.IN_PROGRESS,
            due_date=date(2026, 12, 30),
        ),
        make_task(
            "4",
            TaskStatus.TODO,
            due_date=date(2027, 1, 5),
        ),
    ]

    completions = {
        "1": NOW - timedelta(days=3),
        "2": NOW - timedelta(days=1),
    }

    metrics = calculate_sprint_metrics(
        tasks,
        completions,
        now=NOW,
    )

    assert metrics.total_tasks == 4
    assert metrics.total_completed == 2
    assert metrics.total_in_progress == 1
    assert metrics.total_todo == 1

    assert metrics.completion_rate == 50.0
    assert metrics.velocity == 2

    # Task 1: 5 - 3 = 2 days
    # Task 2: 5 - 1 = 4 days
    # Average: (2 + 4) / 2 = 3 days

    assert metrics.average_lead_time_days == 3.0
    assert metrics.overdue_tasks == 1
    assert metrics.overdue_ratio == 25.0
    assert metrics.lead_time_sample_size == 2
    assert metrics.missing_completion_timestamps == 0


def test_empty_project_metrics():
    metrics = calculate_sprint_metrics(
        [],
        {},
        now=NOW,
    )

    assert metrics.total_tasks == 0
    assert metrics.total_completed == 0
    assert metrics.velocity == 0
    assert metrics.completion_rate == 0
    assert metrics.overdue_ratio == 0
    assert metrics.average_lead_time_days is None
    assert metrics.lead_time_sample_size == 0


def test_deleted_tasks_are_excluded():
    tasks = [
        make_task("1", TaskStatus.TODO),
        make_task(
            "2",
            TaskStatus.DONE,
            deleted_at=NOW,
        ),
    ]

    metrics = calculate_sprint_metrics(
        tasks,
        {"2": NOW - timedelta(days=1)},
        now=NOW,
    )

    assert metrics.total_tasks == 1
    assert metrics.total_completed == 0
    assert metrics.velocity == 0


def test_velocity_excludes_old_completions():
    tasks = [
        make_task(
            "1",
            TaskStatus.DONE,
            created_days_ago=30,
        ),
        make_task("2", TaskStatus.DONE),
    ]

    completions = {
        "1": NOW - timedelta(days=20),
        "2": NOW - timedelta(days=2),
    }

    metrics = calculate_sprint_metrics(
        tasks,
        completions,
        now=NOW,
    )

    assert metrics.total_completed == 2
    assert metrics.velocity == 1
    assert metrics.lead_time_sample_size == 2


def test_velocity_includes_period_boundary():
    task = make_task(
        "1",
        TaskStatus.DONE,
        created_days_ago=20,
    )

    metrics = calculate_sprint_metrics(
        [task],
        {"1": NOW - timedelta(days=14)},
        now=NOW,
    )

    assert metrics.velocity == 1


def test_missing_completion_timestamp():
    task = make_task("1", TaskStatus.DONE)

    metrics = calculate_sprint_metrics(
        [task],
        {},
        now=NOW,
    )

    assert metrics.total_completed == 1
    assert metrics.velocity == 0
    assert metrics.average_lead_time_days is None
    assert metrics.missing_completion_timestamps == 1


@pytest.mark.parametrize(
    "completion",
    [
        NOW + timedelta(days=1),
        NOW - timedelta(days=10),
    ],
)
def test_invalid_completion_timestamps(completion):
    task = make_task("1", TaskStatus.DONE)

    metrics = calculate_sprint_metrics(
        [task],
        {"1": completion},
        now=NOW,
    )

    assert metrics.velocity == 0
    assert metrics.average_lead_time_days is None
    assert metrics.missing_completion_timestamps == 1


def test_audit_creation_timestamp_takes_priority():
    task = make_task(
        "1",
        TaskStatus.DONE,
        created_days_ago=10,
    )

    metrics = calculate_sprint_metrics(
        [task],
        {"1": NOW - timedelta(days=1)},
        now=NOW,
        creation_timestamps={
            "1": NOW - timedelta(days=3),
        },
    )

    assert metrics.average_lead_time_days == 2.0


def test_completed_tasks_are_not_overdue():
    task = make_task(
        "1",
        TaskStatus.DONE,
        due_date=date(2026, 12, 20),
    )

    metrics = calculate_sprint_metrics(
        [task],
        {"1": NOW - timedelta(days=1)},
        now=NOW,
    )

    assert metrics.overdue_tasks == 0
    assert metrics.overdue_ratio == 0


def test_tasks_due_today_are_not_overdue(monkeypatch):
    monkeypatch.setattr(
        "app.services.report_generator.CELERY_TIMEZONE",
        "UTC",
    )

    tasks = [
        make_task(
            "1",
            TaskStatus.TODO,
            due_date=NOW.date(),
        ),
        make_task("2", TaskStatus.IN_PROGRESS),
    ]

    metrics = calculate_sprint_metrics(
        tasks,
        {},
        now=NOW,
    )

    assert metrics.overdue_tasks == 0


def test_reopened_task_not_counted_as_completed():
    task = make_task("1", TaskStatus.IN_PROGRESS)

    metrics = calculate_sprint_metrics(
        [task],
        {"1": NOW - timedelta(days=1)},
        now=NOW,
    )

    assert metrics.total_completed == 0
    assert metrics.velocity == 0
    assert metrics.lead_time_sample_size == 0


def test_reopened_task_clears_audit_completion(
    report_db,
    populated_project,
):
    task = report_db.query(Task).filter(
        Task.project_id == populated_project.id
    ).first()

    reopened_at = datetime.now(timezone.utc)

    report_db.add(
        AuditLog(
            action="TASK_MOVED",
            entity_type="TASK",
            entity_id=task.id,
            entity_name=task.title,
            project_id=populated_project.id,
            actor_name="Test User",
            old_value={"status": "DONE"},
            new_value={"status": "IN_PROGRESS"},
            timestamp=reopened_at,
        )
    )

    task.status = TaskStatus.IN_PROGRESS
    report_db.commit()

    completions = get_completion_timestamps(
        report_db,
        populated_project.id,
        reopened_at + timedelta(seconds=1),
    )

    assert task.id not in completions


# ---------------------------------------------------------
# CSV generation tests
# ---------------------------------------------------------

def test_csv_headers_and_metrics(
    report_db,
    populated_project,
):
    content = generate_sprint_csv(
        populated_project.id,
        db=report_db,
    )

    assert isinstance(content, bytes)

    decoded = content.decode("utf-8-sig")
    rows = list(csv.reader(StringIO(decoded)))

    assert rows[0] == ["SprintPulse Sprint Report"]

    assert [
        "Project",
        populated_project.name,
    ] in rows

    assert ["Metric", "Value"] in rows
    assert ["Total Tasks", "1"] in rows
    assert ["Total Completed", "1"] in rows
    assert ["Velocity (14 Days)", "1"] in rows
    assert ["Average Lead Time (Days)", "2.0"] in rows
    assert ["Overdue Tasks", "0"] in rows

    assert CSV_TASK_HEADERS in rows

    header_index = rows.index(CSV_TASK_HEADERS)
    task_row = rows[header_index + 1]

    assert len(task_row) == len(CSV_TASK_HEADERS)
    assert task_row[1] == "Implement authentication"
    assert task_row[2] == "DONE"
    assert task_row[3] == "HIGH"
    assert task_row[-1] == "No"


def test_csv_utf8_encoding(report_db, report_project):
    content = generate_sprint_csv(
        report_project.id,
        db=report_db,
    )

    assert content.startswith(b"\xef\xbb\xbf")


def test_empty_project_csv(report_db, report_project):
    content = generate_sprint_csv(
        report_project.id,
        db=report_db,
    )

    rows = list(
        csv.reader(
            StringIO(content.decode("utf-8-sig"))
        )
    )

    assert ["Total Tasks", "0"] in rows
    assert ["Total Completed", "0"] in rows
    assert ["Average Lead Time (Days)", "N/A"] in rows
    assert CSV_TASK_HEADERS in rows


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+123",
        "-123",
        "@SUM(A1:A2)",
        "  =1+1",
        "\tExample",
        "\rExample",
        "\nExample",
    ],
)
def test_csv_formula_injection_prevention(value):
    sanitized = sanitize_csv_value(value)

    assert sanitized.startswith("'")


def test_normal_csv_value_unchanged():
    assert sanitize_csv_value("Normal task") == "Normal task"
    assert sanitize_csv_value(None) == ""


# ---------------------------------------------------------
# PDF generation tests
# ---------------------------------------------------------

def test_pdf_generation(report_db, populated_project):
    content = generate_sprint_pdf(
        populated_project.id,
        db=report_db,
    )

    assert isinstance(content, bytes)
    assert content.startswith(b"%PDF-")
    assert content.rstrip().endswith(b"%%EOF")
    assert len(content) > 1000


def test_empty_project_pdf(report_db, report_project):
    content = generate_sprint_pdf(
        report_project.id,
        db=report_db,
    )

    assert content.startswith(b"%PDF-")


@pytest.mark.parametrize(
    "generator",
    [generate_sprint_csv, generate_sprint_pdf],
)
def test_nonexistent_project(report_db, generator):
    with pytest.raises(ValueError, match="Project not found"):
        generator(
            "nonexistent-project",
            db=report_db,
        )


# ---------------------------------------------------------
# Object storage tests
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "report_format, content, content_type, extension",
    [
        (
            ReportFormat.CSV,
            b"Title,Status\nTest,DONE\n",
            "text/csv",
            ".csv",
        ),
        (
            ReportFormat.PDF,
            b"%PDF-1.4\nTest PDF",
            "application/pdf",
            ".pdf",
        ),
    ],
)
def test_store_generated_report(
    report_format,
    content,
    content_type,
    extension,
):
    def validate_upload(
        file,
        object_key,
        content_type,
        size_bytes,
    ):
        assert file.read() == content
        assert size_bytes == len(content)
        assert object_key.startswith(
            "reports/project-1/report-1/"
        )

    with patch(
        "app.services.report_storage.upload_file",
        side_effect=validate_upload,
    ) as mock_upload:

        stored = store_generated_report(
            project_id="project-1",
            report_id="report-1",
            report_format=report_format,
            report_data=content,
        )

    mock_upload.assert_called_once()

    assert stored.filename.endswith(extension)
    assert stored.object_key.endswith(extension)
    assert stored.content_type == content_type
    assert stored.size_bytes == len(content)


def test_empty_report_rejected():
    with pytest.raises(ValueError):
        store_generated_report(
            "project-1",
            "report-1",
            ReportFormat.CSV,
            b"",
        )


def test_invalid_pdf_rejected():
    with pytest.raises(ValueError):
        store_generated_report(
            "project-1",
            "report-1",
            ReportFormat.PDF,
            b"not a pdf",
        )


# ---------------------------------------------------------
# Download token tests
# ---------------------------------------------------------

def test_download_token_generation():
    token = generate_report_download_token()

    assert len(token.token) == 43
    assert len(token.token_hash) == 64

    assert token.token != token.token_hash
    assert hash_download_token(token.token) == token.token_hash

    assert token.expires_at > datetime.now(timezone.utc)


def test_valid_download_token():
    token = generate_report_download_token()

    assert verify_report_download_token(
        token.token,
        token.token_hash,
        token.expires_at,
    ) is True


def test_invalid_download_token():
    token = generate_report_download_token()

    assert verify_report_download_token(
        "invalid-token",
        token.token_hash,
        token.expires_at,
    ) is False


def test_expired_download_token():
    token = generate_report_download_token()

    expired_at = datetime.now(timezone.utc) - timedelta(
        seconds=1
    )

    assert verify_report_download_token(
        token.token,
        token.token_hash,
        expired_at,
    ) is False


def test_missing_download_token():
    assert verify_report_download_token(
        "",
        None,
        None,
    ) is False


def test_token_rotation():
    first = generate_report_download_token()
    second = generate_report_download_token()

    assert first.token != second.token

    assert verify_report_download_token(
        first.token,
        second.token_hash,
        second.expires_at,
    ) is False

    assert verify_report_download_token(
        second.token,
        second.token_hash,
        second.expires_at,
    ) is True


# ---------------------------------------------------------
# Background processing tests
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "report_format",
    [ReportFormat.CSV, ReportFormat.PDF],
)
def test_process_sprint_report(
    report_db,
    populated_project,
    report_format,
):
    report = SprintReport(
        project_id=populated_project.id,
        format=report_format,
        status=ReportStatus.PENDING,
    )

    report_db.add(report)
    report_db.commit()

    report_id = report.id

    with patch(
        "app.services.report_storage.upload_file"
    ) as mock_upload:

        result = process_sprint_report(
            report_id,
            db=report_db,
        )

        mock_upload.assert_called_once()

    report_db.refresh(report)

    assert result["status"] == "COMPLETED"
    assert result["skipped"] is False

    assert report.status == ReportStatus.COMPLETED
    assert report.filename is not None
    assert report.object_key.startswith("reports/")
    assert report.size_bytes > 0
    assert report.completed_at is not None
    assert report.error_message is None

    # Tokens are issued through the authenticated API.
    assert report.download_token_hash is None


def test_duplicate_report_processing_skipped(
    report_db,
    report_project,
):
    report = SprintReport(
        project_id=report_project.id,
        format=ReportFormat.CSV,
        status=ReportStatus.COMPLETED,
    )

    report_db.add(report)
    report_db.commit()

    with patch(
        "app.services.report_service.store_generated_report"
    ) as mock_storage:

        result = process_sprint_report(
            report.id,
            db=report_db,
        )

        mock_storage.assert_not_called()

    assert result["status"] == "COMPLETED"
    assert result["skipped"] is True


def test_report_generation_failure(
    report_db,
    report_project,
):
    report = SprintReport(
        project_id=report_project.id,
        format=ReportFormat.CSV,
        status=ReportStatus.PENDING,
    )

    report_db.add(report)
    report_db.commit()

    report_id = report.id

    with patch(
        "app.services.report_service.store_generated_report",
        side_effect=RuntimeError("Storage unavailable"),
    ):
        with pytest.raises(RuntimeError):
            process_sprint_report(
                report_id,
                db=report_db,
            )

    report_db.refresh(report)

    assert report.status == ReportStatus.FAILED
    assert report.error_message is not None
    assert report.object_key is None
    assert report.filename is None
    assert report.completed_at is None

    # Internal exception details should not reach clients.
    assert "Storage unavailable" not in report.error_message


def test_missing_report_processing(report_db):
    result = process_sprint_report(
        "nonexistent-report",
        db=report_db,
    )

    assert result["status"] == "NOT_FOUND"
    assert result["skipped"] is True


# ============================================================
# Report progress tracking tests
# ============================================================

def test_report_progress_transitions(
    report_db,
    report_project,
):

    from app.services.report_service import (
        claim_pending_report,
        update_report_progress,
    )

    report = SprintReport(
        project_id=report_project.id,
        format=ReportFormat.CSV,
        status=ReportStatus.PENDING,
    )

    report_db.add(report)
    report_db.commit()

    report_id = report.id

    assert report.progress_pct == 0

    assert claim_pending_report(
        report_db,
        report_id,
    )

    report_db.refresh(report)

    assert report.status == ReportStatus.PROCESSING
    assert report.progress_pct == 10

    update_report_progress(
        report_db,
        report_id,
        50,
    )

    report_db.refresh(report)

    assert report.progress_pct == 50

    update_report_progress(
        report_db,
        report_id,
        85,
    )

    report_db.refresh(report)

    assert report.progress_pct == 85


def test_report_progress_cannot_move_backwards(
    report_db,
    report_project,
):

    from app.services.report_service import (
        update_report_progress,
    )

    report = SprintReport(
        project_id=report_project.id,
        format=ReportFormat.CSV,
        status=ReportStatus.PROCESSING,
        progress_pct=50,
    )

    report_db.add(report)
    report_db.commit()

    report_id = report.id

    with pytest.raises(RuntimeError):

        update_report_progress(
            report_db,
            report_id,
            10,
        )

    report_db.refresh(report)

    assert report.progress_pct == 50


@pytest.mark.parametrize(
    "progress",
    [-1, 100, 101],
)
def test_invalid_processing_progress_rejected(
    report_db,
    progress,
):

    from app.services.report_service import (
        update_report_progress,
    )

    with pytest.raises(ValueError):

        update_report_progress(
            report_db,
            "unused-report-id",
            progress,
        )


def test_failed_report_preserves_progress(
    report_db,
    report_project,
):

    from app.services.report_service import (
        mark_report_failed,
    )

    report = SprintReport(
        project_id=report_project.id,
        format=ReportFormat.CSV,
        status=ReportStatus.PROCESSING,
        progress_pct=50,
    )

    report_db.add(report)
    report_db.commit()

    report_id = report.id

    mark_report_failed(
        report_db,
        report_id,
        "Test report failure",
    )

    report_db.refresh(report)

    assert report.status == ReportStatus.FAILED
    assert report.progress_pct == 50


def test_completed_report_progress_is_immutable(
    report_db,
    report_project,
):

    from app.services.report_service import (
        update_report_progress,
    )

    report = SprintReport(
        project_id=report_project.id,
        format=ReportFormat.CSV,
        status=ReportStatus.COMPLETED,
        progress_pct=100,
    )

    report_db.add(report)
    report_db.commit()

    report_id = report.id

    with pytest.raises(RuntimeError):

        update_report_progress(
            report_db,
            report_id,
            85,
        )

    report_db.refresh(report)

    assert report.status == ReportStatus.COMPLETED
    assert report.progress_pct == 100
