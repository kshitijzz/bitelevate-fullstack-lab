
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Response,
)

from sqlalchemy.orm import Session

from app.database import get_db
from app.api.deps import get_current_user

from app.models import (
    SprintReport,
    User,
)

from app.report_schemas import JobStatusResponse

from app.api.v1.endpoints.reports import (
    authorize_report_access,
    prevent_caching,
)


router = APIRouter(
    prefix="/api/v1/jobs",
    tags=["Background Jobs"],
)


@router.get(
    "/{job_id}/status",
    response_model=JobStatusResponse,
)
def get_job_status(
    job_id: str,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieve the current status and progress
    of an asynchronous sprint report job.

    The SprintReport ID acts as the job ID.
    """

    report = db.get(
        SprintReport,
        job_id,
    )

    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Job not found",
        )

    # Reuse the existing report authorization policy.
    authorize_report_access(
        project_id=report.project_id,
        current_user=current_user,
        db=db,
    )

    # Always return fresh progress information.
    prevent_caching(response)

    return JobStatusResponse(
        status=report.status,
        progress_pct=report.progress_pct,
    )
