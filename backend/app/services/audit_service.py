from enum import Enum
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import AuditLog, Task, User
from datetime import date, datetime

def serialize_value(value: Any) -> Any:
    """Convert values into JSON-compatible values."""

    if isinstance(value, Enum):
        return value.value

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    return value


def get_task_snapshot(task: Task) -> dict:
    """Capture the auditable fields of a task."""

    return {
        "title": task.title,
        "description": task.description,
        "status": serialize_value(task.status),
        "priority": task.priority,
        "assignee_id": task.assignee_id,
        "labels": list(task.labels or []),
        "due_date": serialize_value(task.due_date),
    }

def record_audit_log(
    db: Session,
    *,
    action: str,
    task: Task,
    actor: User,
    old_value: Optional[dict] = None,
    new_value: Optional[dict] = None,
) -> AuditLog:
    """Add an audit event to the current database transaction."""

    audit_log = AuditLog(
        action=action,
        entity_type="TASK",
        entity_id=task.id,
        entity_name=task.title,
        project_id=task.project_id,
        actor_id=actor.id,
        actor_name=actor.name,
        old_value=old_value,
        new_value=new_value,
    )

    db.add(audit_log)

    return audit_log


def record_task_created(
    db: Session,
    task: Task,
    actor: User,
) -> AuditLog:
    """Record the creation of a new task."""

    return record_audit_log(
        db,
        action="TASK_CREATED",
        task=task,
        actor=actor,
        old_value=None,
        new_value=get_task_snapshot(task),
    )


def record_task_updated(
    db: Session,
    task: Task,
    actor: User,
    previous_values: dict,
) -> list[AuditLog]:
    """Record only fields whose values actually changed."""

    current_values = get_task_snapshot(task)

    logs = []

    action_map = {
    "status": "TASK_MOVED",
    "priority": "TASK_PRIORITY_CHANGED",
    "title": "TASK_UPDATED",
    "description": "TASK_UPDATED",
    "assignee_id": "TASK_UPDATED",
    "labels": "TASK_UPDATED",
    "due_date": "TASK_UPDATED",
     }

    for field, old_value in previous_values.items():

        new_value = current_values.get(field)

        if old_value == new_value:
            continue

        log = record_audit_log(
            db,
            action=action_map.get(field, "TASK_UPDATED"),
            task=task,
            actor=actor,
            old_value={field: old_value},
            new_value={field: new_value},
        )

        logs.append(log)

    return logs