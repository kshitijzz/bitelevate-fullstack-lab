from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    String,
    Integer,
    DateTime,
    ForeignKey,
)
from sqlalchemy.orm import relationship

from app.models.base import Base, generate_uuid


class TaskAttachment(Base):
    __tablename__ = "task_attachments"

    id = Column(
        String,
        primary_key=True,
        default=generate_uuid,
    )

    task_id = Column(
        String,
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    uploaded_by = Column(
        String,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    filename = Column(
        String(255),
        nullable=False,
    )

    object_key = Column(
        String(512),
        unique=True,
        nullable=False,
    )

    content_type = Column(
        String(100),
        nullable=False,
    )

    size_bytes = Column(
        Integer,
        nullable=False,
    )

    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    task = relationship(
        "Task",
        back_populates="attachments",
    )

    uploader = relationship("User")