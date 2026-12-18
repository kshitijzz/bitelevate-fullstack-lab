import enum
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    String,
    Text,
    Integer,
    DateTime,
    ForeignKey,
    Index,
    Enum as SQLEnum,
)
from sqlalchemy.orm import relationship

from app.models.base import Base, generate_uuid


class TaskStatus(str, enum.Enum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


class Task(Base):
    __tablename__ = "tasks"

    # Composite index for efficient cursor pagination
    __table_args__ = (
        Index("ix_tasks_project_id_id", "project_id", "id"),
    )

    id = Column(
        String,
        primary_key=True,
        default=generate_uuid,
    )

    title = Column(String(255), nullable=False)

    description = Column(Text, nullable=True)

    status = Column(
        SQLEnum(TaskStatus),
        default=TaskStatus.TODO,
        nullable=False,
    )

    priority = Column(
        String,
        default="MEDIUM",
        nullable=False,
    )

    # Optimistic concurrency control
    version = Column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )

    # SQLAlchemy automatically checks and increments
    # the version during ORM updates.
    __mapper_args__ = {
        "version_id_col": version,
    }

    project_id = Column(
        String,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    task_list_id = Column(
        String,
        ForeignKey("task_lists.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    assignee_id = Column(
        String,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
    )

    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    deleted_at = Column(DateTime, nullable=True)

    project = relationship(
        "Project",
        back_populates="tasks",
    )

    task_list = relationship(
        "TaskList",
        back_populates="tasks",
    )

    assignee = relationship(
        "User",
        back_populates="assigned_tasks",
    )

    subtasks = relationship(
        "Subtask",
        back_populates="task",
        cascade="all, delete-orphan",
    )