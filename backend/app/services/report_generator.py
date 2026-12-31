
import csv
import os

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import StringIO, BytesIO
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape

from sqlalchemy.orm import Session

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    getSampleStyleSheet,
    ParagraphStyle,
)
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    LongTable,
)

from app.database import SessionLocal
from app.models import Project, Task, TaskStatus, AuditLog


# ============================================================
# Configuration
# ============================================================

CELERY_TIMEZONE = os.getenv(
    "CELERY_TIMEZONE",
    "UTC",
)

REPORT_NAIVE_DATETIME_TIMEZONE = os.getenv(
    "REPORT_NAIVE_DATETIME_TIMEZONE",
    "UTC",
)

REPORT_PERIOD_DAYS = 14


CSV_TASK_HEADERS = [
    "Task ID",
    "Title",
    "Status",
    "Priority",
    "Assignee ID",
    "Created At",
    "Completed At",
    "Due Date",
    "Lead Time (Days)",
    "Is Overdue",
]


# ============================================================
# Metrics data structure
# ============================================================

@dataclass(frozen=True)
class SprintMetrics:
    total_tasks: int
    total_completed: int
    total_in_progress: int
    total_todo: int
    completion_rate: float
    velocity: int
    average_lead_time_days: float | None
    overdue_tasks: int
    overdue_ratio: float
    lead_time_sample_size: int
    missing_completion_timestamps: int


# ============================================================
# Datetime and calculation utilities
# ============================================================

def normalize_datetime(
    value: datetime,
    *,
    naive_timezone: str = "UTC",
) -> datetime:
    """Normalize a datetime to UTC."""

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=ZoneInfo(naive_timezone)
        )

    return value.astimezone(timezone.utc)


def normalize_task_datetime(
    value: datetime,
) -> datetime:
    """Normalize legacy timezone-naive task timestamps."""

    return normalize_datetime(
        value,
        naive_timezone=REPORT_NAIVE_DATETIME_TIMEZONE,
    )


def safe_percentage(
    numerator: int,
    denominator: int,
) -> float:
    """Calculate a percentage without division-by-zero errors."""

    if denominator == 0:
        return 0.0

    return round(
        (numerator / denominator) * 100,
        2,
    )


def format_datetime(
    value: datetime | None,
) -> str:
    """Return a consistent UTC timestamp."""

    if value is None:
        return ""

    return normalize_datetime(value).isoformat()


def sanitize_csv_value(value) -> str:
    """Mitigate spreadsheet formula injection."""

    if value is None:
        return ""

    text = str(value)

    if (
        text.startswith(("\t", "\r", "\n"))
        or text.lstrip().startswith(
            ("=", "+", "-", "@")
        )
    ):
        return "'" + text

    return text


def is_task_overdue(
    task: Task,
    today,
) -> bool:
    """Determine whether an active task is overdue."""

    return (
        task.deleted_at is None
        and task.status != TaskStatus.DONE
        and task.due_date is not None
        and task.due_date < today
    )


# ============================================================
# Audit timestamp retrieval
# ============================================================

def get_completion_timestamps(
    db: Session,
    project_id: str,
    as_of: datetime,
) -> dict[str, datetime]:
    """
    Retrieve the latest recorded completion for each task.

    If a completed task is reopened, its previous completion
    is removed until it is marked DONE again.
    """

    records = (
        db.query(
            AuditLog.entity_id,
            AuditLog.timestamp,
            AuditLog.old_value,
            AuditLog.new_value,
            AuditLog.action,
        )
        .filter(
            AuditLog.project_id == project_id,
            AuditLog.entity_type == "TASK",
            AuditLog.action.in_(
                ["TASK_MOVED", "TASK_CREATED"]
            ),
            AuditLog.timestamp <= as_of,
        )
        .order_by(
            AuditLog.timestamp.asc(),
            AuditLog.id.asc(),
        )
        .yield_per(1000)
    )

    completion_timestamps = {}

    for record in records:

        old_status = (
            record.old_value or {}
        ).get("status")

        new_status = (
            record.new_value or {}
        ).get("status")

        if (
            new_status == TaskStatus.DONE.value
            and old_status != TaskStatus.DONE.value
        ):
            completion_timestamps[record.entity_id] = (
                normalize_datetime(record.timestamp)
            )

        elif (
            old_status == TaskStatus.DONE.value
            and new_status != TaskStatus.DONE.value
        ):
            # Task was reopened.
            completion_timestamps.pop(
                record.entity_id,
                None,
            )

    return completion_timestamps


def get_creation_timestamps(
    db: Session,
    project_id: str,
    as_of: datetime,
) -> dict[str, datetime]:
    """
    Retrieve reliable creation timestamps from audit logs.

    TASK_CREATED audit timestamps are preferred because
    PostgreSQL stores them with timezone information.
    """

    records = (
        db.query(
            AuditLog.entity_id,
            AuditLog.timestamp,
        )
        .filter(
            AuditLog.project_id == project_id,
            AuditLog.entity_type == "TASK",
            AuditLog.action == "TASK_CREATED",
            AuditLog.timestamp <= as_of,
        )
        .order_by(
            AuditLog.timestamp.asc(),
            AuditLog.id.asc(),
        )
        .yield_per(1000)
    )

    creation_timestamps = {}

    for record in records:

        # Preserve the earliest creation event.
        creation_timestamps.setdefault(
            record.entity_id,
            normalize_datetime(record.timestamp),
        )

    return creation_timestamps


def get_task_created_at(
    task: Task,
    creation_timestamps: dict[str, datetime],
) -> datetime | None:
    """
    Prefer the timezone-aware audit creation timestamp.

    Fall back to the task's original creation timestamp
    using the configured legacy timezone.
    """

    audited_at = creation_timestamps.get(task.id)

    if audited_at is not None:
        return normalize_datetime(audited_at)

    if task.created_at is None:
        return None

    return normalize_task_datetime(
        task.created_at
    )


def get_valid_completion_timestamp(
    task: Task,
    completion_timestamps: dict[str, datetime],
    creation_timestamps: dict[str, datetime],
    now: datetime,
) -> datetime | None:
    """
    Return a valid completion timestamp.

    Reject incomplete tasks, missing timestamps, future
    completions and completions before task creation.
    """

    if task.status != TaskStatus.DONE:
        return None

    completed_at = completion_timestamps.get(task.id)

    if completed_at is None:
        return None

    completed_at = normalize_datetime(completed_at)
    now = normalize_datetime(now)

    if completed_at > now:
        return None

    created_at = get_task_created_at(
        task,
        creation_timestamps,
    )

    if (
        created_at is not None
        and completed_at < created_at
    ):
        return None

    return completed_at


def get_task_lead_time(
    task: Task,
    completed_at: datetime | None,
    *,
    creation_timestamps: dict[str, datetime] | None = None,
) -> float | None:
    """Calculate individual task lead time in days."""

    if (
        task.status != TaskStatus.DONE
        or completed_at is None
    ):
        return None

    created_at = get_task_created_at(
        task,
        creation_timestamps or {},
    )

    if created_at is None:
        return None

    completed_at = normalize_datetime(completed_at)

    duration = (
        completed_at - created_at
    ).total_seconds() / 86400

    if duration < 0:
        return None

    return round(duration, 2)


# ============================================================
# Sprint metrics calculator
# ============================================================

def calculate_sprint_metrics(
    tasks: list[Task],
    completion_timestamps: dict[str, datetime],
    now: datetime | None = None,
    *,
    creation_timestamps: dict[str, datetime] | None = None,
) -> SprintMetrics:
    """Calculate shared metrics for CSV and PDF reports."""

    creation_timestamps = creation_timestamps or {}

    now = normalize_datetime(
        now or datetime.now(timezone.utc)
    )

    today = now.astimezone(
        ZoneInfo(CELERY_TIMEZONE)
    ).date()

    period_start = now - timedelta(
        days=REPORT_PERIOD_DAYS
    )

    active_tasks = [
        task
        for task in tasks
        if task.deleted_at is None
    ]

    total_tasks = len(active_tasks)

    total_completed = 0
    total_in_progress = 0
    total_todo = 0
    overdue_tasks = 0
    velocity = 0

    lead_times = []
    missing_completion_timestamps = 0

    for task in active_tasks:

        if task.status == TaskStatus.DONE:

            total_completed += 1

            completed_at = get_valid_completion_timestamp(
                task,
                completion_timestamps,
                creation_timestamps,
                now,
            )

            if completed_at is None:
                missing_completion_timestamps += 1
                continue

            # Velocity counts currently completed tasks
            # completed during the reporting period.
            if period_start <= completed_at <= now:
                velocity += 1

            created_at = get_task_created_at(
                task,
                creation_timestamps,
            )

            if created_at is not None:

                lead_time = (
                    completed_at - created_at
                ).total_seconds() / 86400

                if lead_time >= 0:
                    # Keep full precision until averaging.
                    lead_times.append(lead_time)

        elif task.status == TaskStatus.IN_PROGRESS:

            total_in_progress += 1

        elif task.status == TaskStatus.TODO:

            total_todo += 1

        if is_task_overdue(task, today):

            overdue_tasks += 1

    average_lead_time = (
        round(
            sum(lead_times) / len(lead_times),
            2,
        )
        if lead_times
        else None
    )

    return SprintMetrics(
        total_tasks=total_tasks,
        total_completed=total_completed,
        total_in_progress=total_in_progress,
        total_todo=total_todo,

        completion_rate=safe_percentage(
            total_completed,
            total_tasks,
        ),

        velocity=velocity,

        average_lead_time_days=average_lead_time,

        overdue_tasks=overdue_tasks,

        overdue_ratio=safe_percentage(
            overdue_tasks,
            total_tasks,
        ),

        lead_time_sample_size=len(lead_times),

        missing_completion_timestamps=(
            missing_completion_timestamps
        ),
    )


# ============================================================
# Shared report data retrieval
# ============================================================

def get_sprint_report_data(
    db: Session,
    project_id: str,
) -> dict:
    """Fetch project data and calculate report metrics."""

    project = db.get(
        Project,
        project_id,
    )

    if project is None:
        raise ValueError("Project not found")

    now = datetime.now(timezone.utc)

    tasks = (
        db.query(Task)
        .filter(
            Task.project_id == project_id,
            Task.deleted_at.is_(None),
        )
        .order_by(
            Task.created_at.asc(),
            Task.id.asc(),
        )
        .all()
    )

    completion_timestamps = get_completion_timestamps(
        db,
        project_id,
        now,
    )

    creation_timestamps = get_creation_timestamps(
        db,
        project_id,
        now,
    )

    metrics = calculate_sprint_metrics(
        tasks,
        completion_timestamps,
        now,
        creation_timestamps=creation_timestamps,
    )

    return {
        "project": project,
        "tasks": tasks,
        "metrics": metrics,

        "completion_timestamps": completion_timestamps,

        "creation_timestamps": creation_timestamps,

        "generated_at": now,

        "period_start": now - timedelta(
            days=REPORT_PERIOD_DAYS
        ),

        "period_end": now,
    }


def get_metric_rows(
    metrics: SprintMetrics,
) -> list:
    """Provide consistent metric labels for CSV and PDF."""

    return [
        (
            "Total Tasks",
            metrics.total_tasks,
        ),
        (
            "Total Completed",
            metrics.total_completed,
        ),
        (
            "Total In Progress",
            metrics.total_in_progress,
        ),
        (
            "Total To Do",
            metrics.total_todo,
        ),
        (
            "Completion Rate (%)",
            metrics.completion_rate,
        ),
        (
            f"Velocity ({REPORT_PERIOD_DAYS} Days)",
            metrics.velocity,
        ),
        (
            "Average Lead Time (Days)",
            metrics.average_lead_time_days
            if metrics.average_lead_time_days is not None
            else "N/A",
        ),
        (
            "Overdue Tasks",
            metrics.overdue_tasks,
        ),
        (
            "Overdue Ratio (%)",
            metrics.overdue_ratio,
        ),
        (
            "Lead Time Sample Size",
            metrics.lead_time_sample_size,
        ),
        (
            "Missing Completion Timestamps",
            metrics.missing_completion_timestamps,
        ),
    ]


# ============================================================
# CSV report generator
# ============================================================

def generate_sprint_csv(
    project_id: str,
    *,
    db: Session | None = None,
) -> bytes:
    """Generate a sprint report as UTF-8 CSV bytes."""

    if db is None:

        with SessionLocal() as session:

            return generate_sprint_csv(
                project_id,
                db=session,
            )

    data = get_sprint_report_data(
        db,
        project_id,
    )

    project = data["project"]
    metrics = data["metrics"]
    tasks = data["tasks"]

    completions = data["completion_timestamps"]
    creations = data["creation_timestamps"]

    generated_at = data["generated_at"]

    today = generated_at.astimezone(
        ZoneInfo(CELERY_TIMEZONE)
    ).date()

    output = StringIO(newline="")
    writer = csv.writer(output)

    # --------------------------------------------------------
    # Report metadata
    # --------------------------------------------------------

    writer.writerow([
        "SprintPulse Sprint Report"
    ])

    writer.writerow([
        "Project",
        sanitize_csv_value(project.name),
    ])

    writer.writerow([
        "Project ID",
        sanitize_csv_value(project.id),
    ])

    writer.writerow([
        "Generated At",
        format_datetime(generated_at),
    ])

    writer.writerow([
        "Period Start",
        format_datetime(data["period_start"]),
    ])

    writer.writerow([
        "Period End",
        format_datetime(data["period_end"]),
    ])

    writer.writerow([])

    # --------------------------------------------------------
    # Summary metrics
    # --------------------------------------------------------

    writer.writerow([
        "Metric",
        "Value",
    ])

    writer.writerows(
        get_metric_rows(metrics)
    )

    writer.writerow([])

    # --------------------------------------------------------
    # Detailed task records
    # --------------------------------------------------------

    writer.writerow(CSV_TASK_HEADERS)

    for task in tasks:

        created_at = get_task_created_at(
            task,
            creations,
        )

        completed_at = get_valid_completion_timestamp(
            task,
            completions,
            creations,
            generated_at,
        )

        lead_time = get_task_lead_time(
            task,
            completed_at,
            creation_timestamps=creations,
        )

        is_overdue = is_task_overdue(
            task,
            today,
        )

        writer.writerow([
            sanitize_csv_value(task.id),

            sanitize_csv_value(task.title),

            task.status.value,

            sanitize_csv_value(task.priority),

            sanitize_csv_value(task.assignee_id),

            format_datetime(created_at),

            format_datetime(completed_at),

            task.due_date.isoformat()
            if task.due_date
            else "",

            lead_time
            if lead_time is not None
            else "N/A",

            "Yes" if is_overdue else "No",
        ])

    # UTF-8 BOM improves compatibility with Excel.
    return output.getvalue().encode("utf-8-sig")


# ============================================================
# PDF footer
# ============================================================

def add_pdf_footer(
    canvas,
    document,
):
    """Add a consistent footer to every PDF page."""

    canvas.saveState()

    canvas.setStrokeColor(
        colors.HexColor("#CBD5E1")
    )

    canvas.line(
        36,
        42,
        A4[0] - 36,
        42,
    )

    canvas.setFont(
        "Helvetica",
        8,
    )

    canvas.setFillColor(
        colors.HexColor("#64748B")
    )

    canvas.drawString(
        36,
        28,
        "Generated by SprintPulse Report Engine",
    )

    canvas.drawRightString(
        A4[0] - 36,
        28,
        f"Page {document.page}",
    )

    canvas.restoreState()


# ============================================================
# PDF report generator
# ============================================================

def generate_sprint_pdf(
    project_id: str,
    *,
    db: Session | None = None,
) -> bytes:
    """Generate a styled sprint report as PDF bytes."""

    if db is None:

        with SessionLocal() as session:

            return generate_sprint_pdf(
                project_id,
                db=session,
            )

    data = get_sprint_report_data(
        db,
        project_id,
    )

    project = data["project"]
    metrics = data["metrics"]
    tasks = data["tasks"]

    completions = data["completion_timestamps"]
    creations = data["creation_timestamps"]

    generated_at = data["generated_at"]

    buffer = BytesIO()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=60,
        title="SprintPulse Sprint Report",
        author="SprintPulse",
    )

    styles = getSampleStyleSheet()

    # --------------------------------------------------------
    # PDF styles
    # --------------------------------------------------------

    styles.add(
        ParagraphStyle(
            name="ReportTitle",
            fontName="Helvetica-Bold",
            fontSize=24,
            leading=30,
            textColor=colors.HexColor("#172554"),
            spaceAfter=12,
        )
    )

    styles.add(
        ParagraphStyle(
            name="ReportSection",
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            textColor=colors.HexColor("#172554"),
            spaceBefore=14,
            spaceAfter=10,
        )
    )

    styles.add(
        ParagraphStyle(
            name="TaskCell",
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            splitLongWords=True,
        )
    )

    styles.add(
        ParagraphStyle(
            name="ReportNote",
            fontSize=9,
            leading=13,
            textColor=colors.HexColor("#64748B"),
        )
    )

    elements = []

    # --------------------------------------------------------
    # Report header
    # --------------------------------------------------------

    elements.append(
        Paragraph(
            "SprintPulse",
            styles["ReportTitle"],
        )
    )

    elements.append(
        Paragraph(
            "Sprint Performance Report",
            styles["Heading2"],
        )
    )

    elements.append(
        Paragraph(
            f"<b>Project:</b> {escape(project.name)}",
            styles["Normal"],
        )
    )

    elements.append(
        Spacer(1, 6)
    )

    elements.append(
        Paragraph(
            "<b>Reporting Period (UTC):</b> "
            f"{data['period_start']:%Y-%m-%d %H:%M} to "
            f"{data['period_end']:%Y-%m-%d %H:%M}",
            styles["Normal"],
        )
    )

    elements.append(
        Paragraph(
            "<b>Generated At (UTC):</b> "
            f"{generated_at:%Y-%m-%d %H:%M}",
            styles["Normal"],
        )
    )

    elements.append(
        Spacer(1, 16)
    )

    # --------------------------------------------------------
    # Performance summary
    # --------------------------------------------------------

    elements.append(
        Paragraph(
            "Performance Summary",
            styles["ReportSection"],
        )
    )

    metric_rows = [
        ["Metric", "Value"],
        *[
            [label, str(value)]
            for label, value in get_metric_rows(metrics)
        ],
    ]

    metrics_table = Table(
        metric_rows,
        colWidths=[
            document.width * 0.7,
            document.width * 0.3,
        ],
        repeatRows=1,
    )

    metrics_table.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, 0),
                colors.HexColor("#172554"),
            ),
            (
                "TEXTCOLOR",
                (0, 0),
                (-1, 0),
                colors.white,
            ),
            (
                "FONTNAME",
                (0, 0),
                (-1, 0),
                "Helvetica-Bold",
            ),
            (
                "ROWBACKGROUNDS",
                (0, 1),
                (-1, -1),
                [
                    colors.white,
                    colors.HexColor("#F1F5F9"),
                ],
            ),
            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                10,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "ALIGN",
                (1, 1),
                (1, -1),
                "RIGHT",
            ),
            (
                "LINEBELOW",
                (0, 0),
                (-1, 0),
                1,
                colors.HexColor("#CBD5E1"),
            ),
        ])
    )

    elements.append(metrics_table)

    elements.append(
        Spacer(1, 12)
    )

    # --------------------------------------------------------
    # Calculation methodology
    # --------------------------------------------------------

    elements.append(
        Paragraph(
            f"Velocity counts currently completed tasks "
            f"whose latest valid completion occurred within "
            f"the last {REPORT_PERIOD_DAYS} days. "
            "Other task counts reflect the current project "
            "snapshot. Lead time uses creation and completion "
            "audit timestamps whenever available. Legacy "
            "creation timestamps use the configured timezone. "
            "Tasks with missing or invalid completion dates "
            "are excluded from velocity and lead time "
            "calculations. Overdue ratio is calculated as "
            "overdue incomplete tasks divided by total "
            "active tasks.",
            styles["ReportNote"],
        )
    )

    # --------------------------------------------------------
    # Detailed task table
    # --------------------------------------------------------

    elements.append(
        Paragraph(
            "Task Details",
            styles["ReportSection"],
        )
    )

    task_rows = [
        [
            "Title",
            "Status",
            "Priority",
            "Due Date",
            "Lead Time",
        ]
    ]

    for task in tasks:

        completed_at = get_valid_completion_timestamp(
            task,
            completions,
            creations,
            generated_at,
        )

        lead_time = get_task_lead_time(
            task,
            completed_at,
            creation_timestamps=creations,
        )

        task_rows.append([
            Paragraph(
                escape(task.title),
                styles["TaskCell"],
            ),

            task.status.value,

            Paragraph(
                escape(str(task.priority)),
                styles["TaskCell"],
            ),

            task.due_date.isoformat()
            if task.due_date
            else "-",

            f"{lead_time:.2f} days"
            if lead_time is not None
            else "N/A",
        ])

    # Handle empty projects gracefully.
    if not tasks:

        elements.append(
            Paragraph(
                "No tasks are available for this project.",
                styles["Normal"],
            )
        )

    else:

        task_table = LongTable(
            task_rows,
            colWidths=[
                document.width * 0.36,
                document.width * 0.20,
                document.width * 0.13,
                document.width * 0.16,
                document.width * 0.15,
            ],
            repeatRows=1,
        )

        task_table.setStyle(
            TableStyle([
                (
                    "BACKGROUND",
                    (0, 0),
                    (-1, 0),
                    colors.HexColor("#172554"),
                ),
                (
                    "TEXTCOLOR",
                    (0, 0),
                    (-1, 0),
                    colors.white,
                ),
                (
                    "FONTNAME",
                    (0, 0),
                    (-1, 0),
                    "Helvetica-Bold",
                ),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [
                        colors.white,
                        colors.HexColor("#F1F5F9"),
                    ],
                ),
                (
                    "GRID",
                    (0, 0),
                    (-1, -1),
                    0.25,
                    colors.HexColor("#CBD5E1"),
                ),
                (
                    "FONTSIZE",
                    (0, 0),
                    (-1, -1),
                    8,
                ),
                (
                    "VALIGN",
                    (0, 0),
                    (-1, -1),
                    "TOP",
                ),
                (
                    "TOPPADDING",
                    (0, 0),
                    (-1, -1),
                    7,
                ),
                (
                    "BOTTOMPADDING",
                    (0, 0),
                    (-1, -1),
                    7,
                ),
            ])
        )

        elements.append(task_table)

    # --------------------------------------------------------
    # Build PDF document
    # --------------------------------------------------------

    document.build(
        elements,
        onFirstPage=add_pdf_footer,
        onLaterPages=add_pdf_footer,
    )

    return buffer.getvalue()
