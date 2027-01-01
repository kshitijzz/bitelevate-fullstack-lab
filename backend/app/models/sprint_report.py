
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import (
    Column,
    String,
    Integer,
    Text,
    DateTime,
    ForeignKey,
    Index,
    CheckConstraint,
    Enum as SQLEnum,
)
from sqlalchemy.orm import relationship

from app.models.base import Base, generate_uuid


class ReportFormat(str, Enum):
    CSV = "CSV"
    PDF = "PDF"


class ReportStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class SprintReport(Base):
    __tablename__ = "sprint_reports"

    id = Column(
        String,
        primary_key=True,
        default=generate_uuid,
    )

    project_id = Column(
        String,
        ForeignKey(
            "projects.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    requested_by = Column(
        String,
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    format = Column(
        SQLEnum(
            ReportFormat,
            name="sprint_report_format",
        ),
        nullable=False,
    )

    status = Column(
        SQLEnum(
            ReportStatus,
            name="sprint_report_status",
        ),
        default=ReportStatus.PENDING,
        nullable=False,
    )

    progress_pct = Column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    filename = Column(
        String(255),
        nullable=True,
    )

    object_key = Column(
        String(512),
        unique=True,
        nullable=True,
    )

    size_bytes = Column(
        Integer,
        nullable=True,
    )

    download_token_hash = Column(
        String(64),
        unique=True,
        nullable=True,
    )

    expires_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    error_message = Column(
        Text,
        nullable=True,
    )

    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    completed_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    project = relationship(
        "Project",
        back_populates="sprint_reports",
    )

    requester = relationship(
        "User",
        foreign_keys=[requested_by],
    )

    __table_args__ = (
        Index(
            "ix_sprint_reports_project_created_at",
            "project_id",
            "created_at",
        ),
        Index(
            "ix_sprint_reports_requested_by",
            "requested_by",
        ),
        Index(
            "ix_sprint_reports_status",
            "status",
        ),
        CheckConstraint(
            "progress_pct >= 0 AND progress_pct <= 100",
            name="ck_sprint_reports_progress_pct",
        ),
    )
