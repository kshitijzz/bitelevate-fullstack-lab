
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import ReportFormat, ReportStatus


class SprintReportCreate(BaseModel):
    format: ReportFormat


class SprintReportResponse(BaseModel):

    model_config = ConfigDict(
        from_attributes=True
    )

    id: str
    project_id: str
    requested_by: str | None

    format: ReportFormat
    status: ReportStatus

    progress_pct: int = Field(
        ge=0,
        le=100,
    )

    filename: str | None = None
    size_bytes: int | None = None

    error_message: str | None = None

    created_at: datetime
    completed_at: datetime | None = None


class SprintReportListResponse(BaseModel):

    items: list[SprintReportResponse]

    limit: int
    offset: int
    has_more: bool


class ReportTokenResponse(BaseModel):

    token: str
    expires_at: datetime


class ReportDownloadRequest(BaseModel):

    token: str = Field(
        min_length=43,
        max_length=43,
    )


class ReportDownloadResponse(BaseModel):

    url: str
    filename: str
    expires_in: int

class JobStatusResponse(BaseModel):

    status: ReportStatus

    progress_pct: int = Field(
        ge=0,
        le=100,
    )