
import logging

from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.database import SessionLocal

from app.models import (
    SprintReport,
    ReportFormat,
    ReportStatus,
)

from app.services.report_generator import (
    generate_sprint_csv,
    generate_sprint_pdf,
)

from app.services.report_storage import (
    StoredReport,
    store_generated_report,
    remove_generated_report,
)


logger = logging.getLogger(__name__)


# ============================================================
# Supported report generators
# ============================================================

REPORT_GENERATORS = {
    ReportFormat.CSV: generate_sprint_csv,
    ReportFormat.PDF: generate_sprint_pdf,
}


# ============================================================
# Atomic report claiming
# ============================================================

def claim_pending_report(
    db: Session,
    report_id: str,
) -> bool:
    """
    Atomically transition a report from PENDING
    to PROCESSING.

    Prevent multiple workers from processing
    the same report simultaneously.
    """

    statement = (
        update(SprintReport)
        .where(
            SprintReport.id == report_id,
            SprintReport.status == ReportStatus.PENDING,
        )
        .values(
            status=ReportStatus.PROCESSING,
            progress_pct=10,
            error_message=None,
        )
        .execution_options(
            synchronize_session=False
        )
    )

    result = db.execute(statement)

    claimed = result.rowcount == 1

    db.commit()

    return claimed

# ============================================================
# Report progress tracking
# ============================================================

def update_report_progress(
    db: Session,
    report_id: str,
    progress_pct: int,
) -> None:
    """
    Update progress for an actively processing report.

    Progress must increase monotonically and remain
    below 100 until the report is fully completed.
    """

    if not 0 <= progress_pct < 100:
        raise ValueError(
            "Processing progress must be between 0 and 99"
        )

    statement = (
        update(SprintReport)
        .where(
            SprintReport.id == report_id,
            SprintReport.status == ReportStatus.PROCESSING,
            SprintReport.progress_pct <= progress_pct,
        )
        .values(
            progress_pct=progress_pct,
        )
        .execution_options(
            synchronize_session=False
        )
    )

    result = db.execute(statement)

    if result.rowcount != 1:
        db.rollback()

        raise RuntimeError(
            "Report is no longer processing "
            "or progress would move backwards"
        )

    db.commit()

# ============================================================
# Report failure handling
# ============================================================

def mark_report_failed(
    db: Session,
    report_id: str,
    error_message: str,
) -> None:
    """Mark a processing report as failed."""

    db.rollback()

    statement = (
        update(SprintReport)
        .where(
            SprintReport.id == report_id,
            SprintReport.status == ReportStatus.PROCESSING,
        )
        .values(
            status=ReportStatus.FAILED,
            error_message=error_message,
            filename=None,
            object_key=None,
            size_bytes=None,
            completed_at=None,
            download_token_hash=None,
            expires_at=None,
        )
        .execution_options(
            synchronize_session=False
        )
    )

    db.execute(statement)

    db.commit()


def cleanup_uploaded_report(
    stored: StoredReport,
) -> None:
    """Attempt to remove an unused uploaded report."""

    try:

        remove_generated_report(
            stored.object_key
        )

    except Exception:

        logger.exception(
            "Failed to clean up report object: %s",
            stored.object_key,
        )


# ============================================================
# Main report processing service
# ============================================================

def process_sprint_report(
    report_id: str,
    *,
    db: Session | None = None,
) -> dict:
    """
    Generate a pending sprint report.

    Workflow:
        1. Atomically claim the report.
        2. Generate CSV or PDF bytes.
        3. Upload the generated file.
        4. Save report metadata.
        5. Mark the report COMPLETED.

    Duplicate jobs are safely skipped.
    """

    if db is None:

        with SessionLocal() as session:

            return process_sprint_report(
                report_id,
                db=session,
            )

    # --------------------------------------------------------
    # Claim report
    # --------------------------------------------------------

    if not claim_pending_report(
        db,
        report_id,
    ):

        existing_report = db.get(
            SprintReport,
            report_id,
        )

        if existing_report is None:

            logger.warning(
                "Sprint report not found: %s",
                report_id,
            )

            return {
                "report_id": report_id,
                "status": "NOT_FOUND",
                "skipped": True,
            }

        return {
            "report_id": report_id,
            "status": existing_report.status.value,
            "skipped": True,
        }

    stored = None

    try:

        # ----------------------------------------------------
        # Retrieve report information
        # ----------------------------------------------------

        report = db.get(
            SprintReport,
            report_id,
        )

        if report is None:

            return {
                "report_id": report_id,
                "status": "NOT_FOUND",
                "skipped": True,
            }

        project_id = report.project_id

        report_format = report.format

        generator = REPORT_GENERATORS.get(
            report_format
        )

        if generator is None:

            raise ValueError(
                "Unsupported report format"
            )

        logger.info(
            "Generating %s sprint report: %s",
            report_format.value,
            report_id,
        )

        # ----------------------------------------------------
        # Generate report bytes
        # ----------------------------------------------------

        report_data = generator(
            project_id,
            db=db,
        )

        # End the read transaction before the network upload.
        db.rollback()

        # Report generation completed.
        update_report_progress(
            db,
            report_id,
            50,
        )

        # ----------------------------------------------------
        # Upload report to MinIO
        # ----------------------------------------------------

        stored = store_generated_report(
            project_id=project_id,
            report_id=report_id,
            report_format=report_format,
            report_data=report_data,
        )
        # Report uploaded successfully.
        update_report_progress(
            db,
            report_id,
            85,
        )

        # ----------------------------------------------------
        # Persist generated report metadata
        # ----------------------------------------------------

        statement = (
            update(SprintReport)
            .where(
                SprintReport.id == report_id,
                SprintReport.status
                == ReportStatus.PROCESSING,
            )
            .values(
                filename=stored.filename,
                object_key=stored.object_key,
                size_bytes=stored.size_bytes,
                status=ReportStatus.COMPLETED,
                progress_pct=100,
                completed_at=datetime.now(
                    timezone.utc
                ),
                error_message=None,
            )
            .execution_options(
                synchronize_session=False
            )
        )

        result = db.execute(statement)

        if result.rowcount != 1:

            raise RuntimeError(
                "Report record changed during generation"
            )

        db.commit()

        logger.info(
            "Sprint report completed: %s",
            report_id,
        )

        return {
            "report_id": report_id,
            "status": ReportStatus.COMPLETED.value,
            "size_bytes": stored.size_bytes,
            "skipped": False,
        }

    except Exception:

        logger.exception(
            "Sprint report generation failed: %s",
            report_id,
        )

        db.rollback()

        # ----------------------------------------------------
        # Reconcile database state before deleting an object.
        #
        # A commit can succeed on the database server even
        # if the application loses its connection before
        # receiving confirmation.
        # ----------------------------------------------------

        try:

            current_report = db.get(
                SprintReport,
                report_id,
            )

            if (
                stored is not None
                and current_report is not None
                and current_report.status
                == ReportStatus.COMPLETED
                and current_report.object_key
                == stored.object_key
            ):

                return {
                    "report_id": report_id,
                    "status": ReportStatus.COMPLETED.value,
                    "size_bytes": stored.size_bytes,
                    "skipped": False,
                }

            if stored is not None:

                cleanup_uploaded_report(stored)

            mark_report_failed(
                db,
                report_id,
                "Report generation failed. Please request a new report.",
            )

        except Exception:

            logger.exception(
                "Could not reconcile failed report: %s",
                report_id,
            )

            db.rollback()

            raise

        # Re-raise so Celery records a failed execution.
        raise
