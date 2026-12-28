from sqlalchemy import Column, String, Boolean, ForeignKey
from sqlalchemy.orm import relationship

from app.models.base import Base, generate_uuid


class Subtask(Base):
    __tablename__ = "subtasks"

    id = Column(
        String,
        primary_key=True,
        default=generate_uuid
    )

    title = Column(String(255), nullable=False)

    is_completed = Column(
        Boolean,
        default=False,
        nullable=False
    )

    task_id = Column(
        String,
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    task = relationship(
        "Task",
        back_populates="subtasks"
    )