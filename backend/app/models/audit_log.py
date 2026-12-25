from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    String,
    DateTime,
    ForeignKey,
    Index,
    JSON,
)
from sqlalchemy.orm import relationship

from app.models.base import Base, generate_uuid


class AuditLog(Base):
    __tablename__ = "audit_logs"

    __table_args__ = (
        Index(
            "ix_audit_logs_project_timestamp",
            "project_id",
            "timestamp",
        ),
    )

    id = Column(
        String,
        primary_key=True,
        default=generate_uuid,
    )

    action = Column(
        String(50),
        nullable=False,
    )

    entity_type = Column(
        String(50),
        nullable=False,
    )

    entity_id = Column(
        String,
        nullable=False,
    )

    entity_name = Column(
        String(255),
        nullable=False,
    )

    project_id = Column(
        String,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    actor_id = Column(
        String,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    actor_name = Column(
        String(255),
        nullable=False,
    )

    old_value = Column(
        JSON,
        nullable=True,
    )

    new_value = Column(
        JSON,
        nullable=True,
    )

    timestamp = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    actor = relationship("User")

    project = relationship(
        "Project",
        back_populates="audit_logs",
    )