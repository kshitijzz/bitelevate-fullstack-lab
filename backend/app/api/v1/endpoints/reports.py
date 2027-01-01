
import logging

from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.database import get_db

from app.api.deps import (
    get_current_user,
    check_project_permission,
)

from app.models import (
    Project,
    User,
    ProjectRole,
    SprintReport,
    ReportStatus,
)

from app.core.worker import generate_sprint_report

from app.report_schemas import (
    SprintReportCreate,
    SprintReportResponse,
    SprintReportListResponse,
    ReportTokenResponse,
    ReportDownloadRequest,
    ReportDownloadResponse,
)

from app.services.report_storage import (
    REPORT_DOWNLOAD_URL_EXPIRATION_SECONDS,
    generate_report_download_token,
    verify_report_download_token,
    create_report_download_url,
)


logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/api/v1/projects",
    tags=["Sprint Reports"],
)


REPORT_MANAGEMENT_ROLES = {
    ProjectRole.ADMIN,
    ProjectRole.PROJECT_MANAGER,
}


# ============================================================
# Authorization helpers
# ============================================================

def authorize_report_access(
    project_id: str,
    current_user: User,
    db: Session,
) -> None:

    check_project_permission(
        db,
        project_id,
        current_user.id,
        REPORT_MANAGEMENT_ROLES,
    )

    if db.get(Project, project_id) is None:

        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )


def get_project_report(
    db: Session,
    project_id: str,
    report_id: str,
    *,
    lock: bool = False,
) -> SprintReport:

    query = db.query(SprintReport).filter(
        SprintReport.id == report_id,
        SprintReport.project_id == project_id,
    )

    if lock:
        query = query.with_for_update()

    report = query.first()

    if report is None:

        raise HTTPException(
            status_code=404,
            detail="Sprint report not found",
        )

    return report


def ensure_report_completed(
    report: SprintReport,
) -> None:

    if report.status != ReportStatus.COMPLETED:

        raise HTTPException(
            status_code=409,
            detail="Report is not ready for download",
        )

    if not report.object_key or not report.filename:

        raise HTTPException(
            status_code=409,
            detail="Report file is unavailable",
        )


def prevent_caching(
    response: Response,
) -> None:

    response.headers["Cache-Control"] = (
        "private, no-store"
    )

    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )


# ============================================================
# Request asynchronous report generation
# ============================================================

@router.post(
    "/{project_id}/reports",
    response_model=SprintReportResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_sprint_report(
    project_id: str,
    payload: SprintReportCreate,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):

    authorize_report_access(
        project_id,
        current_user,
        db,
    )

    report = SprintReport(
        project_id=project_id,
        requested_by=current_user.id,
        format=payload.format,
        status=ReportStatus.PENDING,
    )

    db.add(report)

    db.commit()

    db.refresh(report)

    report_id = report.id

    # Commit before enqueueing so the worker can
    # find the report in its independent DB session.

    try:

        generate_sprint_report.delay(
            report_id
        )

    except Exception:

        logger.exception(
            "Could not enqueue sprint report: %s",
            report_id,
        )

        db.rollback()

        # Only mark a still-pending report as failed.
        # A worker may already have received the job.

        statement = (
            update(SprintReport)
            .where(
                SprintReport.id == report_id,
                SprintReport.status
                == ReportStatus.PENDING,
            )
            .values(
                status=ReportStatus.FAILED,
                error_message=(
                    "Could not queue report generation. "
                    "Please try again."
                ),
            )
            .execution_options(
                synchronize_session=False
            )
        )

        result = db.execute(statement)

        marked_failed = result.rowcount == 1

        db.commit()

        if marked_failed:

            raise HTTPException(
                status_code=503,
                detail=(
                    "Report generation service "
                    "is temporarily unavailable"
                ),
            )

    db.refresh(report)

    prevent_caching(response)

    response.headers["Location"] = (
        f"/api/v1/projects/{project_id}"
        f"/reports/{report_id}"
    )

    return report


# ============================================================
# List project reports
# ============================================================

@router.get(
    "/{project_id}/reports",
    response_model=SprintReportListResponse,
)
def list_sprint_reports(
    project_id: str,
    response: Response,
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
    ),
    offset: int = Query(
        default=0,
        ge=0,
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):

    authorize_report_access(
        project_id,
        current_user,
        db,
    )

    reports = (
        db.query(SprintReport)
        .filter(
            SprintReport.project_id
            == project_id
        )
        .order_by(
            SprintReport.created_at.desc(),
            SprintReport.id.desc(),
        )
        .offset(offset)
        .limit(limit + 1)
        .all()
    )

    has_more = len(reports) > limit

    prevent_caching(response)

    return {
        "items": reports[:limit],
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
    }


# ============================================================
# Get report generation status
# ============================================================

@router.get(
    "/{project_id}/reports/{report_id}",
    response_model=SprintReportResponse,
)
def get_sprint_report(
    project_id: str,
    report_id: str,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):

    authorize_report_access(
        project_id,
        current_user,
        db,
    )

    report = get_project_report(
        db,
        project_id,
        report_id,
    )

    prevent_caching(response)

    return report


# ============================================================
# Issue a secure download token
# ============================================================

@router.post(
    "/{project_id}/reports/{report_id}/token",
    response_model=ReportTokenResponse,
)
def issue_report_download_token(
    project_id: str,
    report_id: str,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):

    authorize_report_access(
        project_id,
        current_user,
        db,
    )

    report = get_project_report(
        db,
        project_id,
        report_id,
        lock=True,
    )

    ensure_report_completed(report)

    download_token = (
        generate_report_download_token()
    )

    report.download_token_hash = (
        download_token.token_hash
    )

    report.expires_at = (
        download_token.expires_at
    )

    db.commit()

    prevent_caching(response)

    return ReportTokenResponse(
        token=download_token.token,
        expires_at=download_token.expires_at,
    )


# ============================================================
# Validate token and generate presigned download URL
# ============================================================

@router.post(
    "/{project_id}/reports/{report_id}/download",
    response_model=ReportDownloadResponse,
)
def download_sprint_report(
    project_id: str,
    report_id: str,
    payload: ReportDownloadRequest,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):

    authorize_report_access(
        project_id,
        current_user,
        db,
    )

    report = get_project_report(
        db,
        project_id,
        report_id,
        lock=True,
    )

    ensure_report_completed(report)

    valid_token = verify_report_download_token(
        token=payload.token,
        stored_token_hash=report.download_token_hash,
        expires_at=report.expires_at,
    )

    if not valid_token:

        raise HTTPException(
            status_code=403,
            detail="Invalid or expired download token",
        )

    expires_at = report.expires_at

    # SQLite may return timezone-naive timestamps.
    if expires_at.tzinfo is None:

        expires_at = expires_at.replace(
            tzinfo=timezone.utc
        )

    remaining_seconds = int(
        (
            expires_at
            - datetime.now(timezone.utc)
        ).total_seconds()
    )

    if remaining_seconds < 1:

        raise HTTPException(
            status_code=403,
            detail="Download token has expired",
        )

    expires_in = min(
        remaining_seconds,
        REPORT_DOWNLOAD_URL_EXPIRATION_SECONDS,
    )

    filename = report.filename

    try:

        url = create_report_download_url(
            object_key=report.object_key,
            filename=filename,
            expires_in=expires_in,
        )

    except Exception:

        logger.exception(
            "Could not generate report download URL: %s",
            report_id,
        )

        raise HTTPException(
            status_code=503,
            detail="Report download is temporarily unavailable",
        )

    db.commit()

    prevent_caching(response)

    return ReportDownloadResponse(
        url=url,
        filename=filename,
        expires_in=expires_in,
    )
