from datetime import datetime, timezone
from typing import Optional, List

from sqlalchemy import func, select
from sqlalchemy.orm import Query
from sqlalchemy.dialects.postgresql import JSONB

from app.models import Task
from app.models.task import TaskStatus


def apply_task_filters(
    query: Query,
    *,
    current_user_id: str,
    priority: Optional[str] = None,
    assignee: Optional[str] = None,
    labels: Optional[List[str]] = None,
    due_date: Optional[str] = None,
) -> Query:
    """Apply optional filters to an existing task query."""

    # 1. Priority filter
    if priority:
        query = query.filter(
            Task.priority == priority.upper()
        )

    # 2. Assignee filter
    if assignee == "me":
        query = query.filter(
            Task.assignee_id == current_user_id
        )

    elif assignee == "unassigned":
        query = query.filter(
            Task.assignee_id.is_(None)
        )

    elif assignee:
        query = query.filter(
            Task.assignee_id == assignee
        )

    # 3. Labels filter
    if labels:
        normalized_labels = list(dict.fromkeys(
            label.strip().lower()
            for label in labels
            if label.strip()
        ))

        if normalized_labels:
            dialect = query.session.get_bind(
                mapper=Task
            ).dialect.name

            if dialect == "sqlite":
                label_items = func.json_each(
                    Task.labels
                ).table_valued(
                    "key",
                    "value",
                ).alias("task_label")

            elif dialect == "postgresql":
                label_items = func.jsonb_array_elements_text(
                    Task.labels.cast(JSONB)
                ).table_valued(
                    "value"
                ).render_derived().alias("task_label")

            else:
                raise NotImplementedError(
                    f"Unsupported database dialect: {dialect}"
                )

            label_exists = (
                select(1)
                .select_from(label_items)
                .where(
                    label_items.c.value.in_(
                        normalized_labels
                    )
                )
                .correlate(Task)
                .exists()
            )

            query = query.filter(label_exists)

    # 4. Due date filter
    today = datetime.now(timezone.utc).date()

    if due_date == "overdue":
        query = query.filter(
            Task.due_date < today,
            Task.status != TaskStatus.DONE,
        )

    elif due_date == "today":
        query = query.filter(
            Task.due_date == today
        )

    elif due_date == "upcoming":
        query = query.filter(
            Task.due_date > today
        )

    return query