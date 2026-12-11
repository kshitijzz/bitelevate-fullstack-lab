
from datetime import datetime, timezone

from sqlalchemy import Column, String, DateTime, ForeignKey
from sqlalchemy.orm import relationship

from app.models.base import Base, generate_uuid


class TaskList(Base):
    __tablename__ = "task_lists"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False)

    project_id = Column(
        String,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc)
    )

    project = relationship("Project", back_populates="task_lists")

    tasks = relationship(
        "Task",
        back_populates="task_list",
        cascade="all, delete-orphan"
    )
