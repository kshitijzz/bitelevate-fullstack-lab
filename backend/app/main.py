from app.core import config

import os
import logging

from fastapi import BackgroundTasks

from app.core.worker import (
    dispatch_task_assignment_email,
)

from app.services.email_service import env_bool

from app.api.v1.endpoints.attachments import (
    router as attachments_router,
)
from app.api.v1.endpoints.reports import (
    router as reports_router,
)
from app.api.v1.endpoints.jobs import (
    router as jobs_router,
)

from datetime import datetime, timezone
from typing import List, Literal, Optional

from sqlalchemy.orm.exc import StaleDataError
from app.services.task_filter_service import apply_task_filters
from app.services.task_search_service import (
    TaskSearchResponse,
    search_task_results,
)

from app.services.audit_service import (
    get_task_snapshot,
    record_task_created,
    record_task_updated,
)

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Response,
)

from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.exception_handlers import (
    request_validation_exception_handler,
)
from fastapi.encoders import jsonable_encoder

from starlette.concurrency import run_in_threadpool

from sqlalchemy.orm import (
    Session,
    joinedload,
    selectinload,
)

from app.database import engine, SessionLocal, get_db
from app.api.v1.endpoints.auth import router as auth_router

from app.api.v1.endpoints.websockets import (
    router as websocket_router,
)

from app.core.websockets import manager

from app.api.deps import (
    get_current_user,
    require_role,
    check_project_permission,
    READ_ROLES,
    WRITE_ROLES,
    MANAGEMENT_ROLES,
)

from app.models import (
    Base,
    Project,
    Subtask,
    Task,
    Workspace,
    User,
    ProjectMember,
    ProjectRole,
    AuditLog,
)

from app.models.refresh_token import RefreshToken

from app.schemas import (
    ProjectCreate,
    ProjectResponse,
    SubtaskCreate,
    SubtaskResponse,
    SubtaskUpdate,
    TaskCreate,
    TaskPaginationResponse,
    TaskResponse,
    TaskUpdate,
    WorkspaceCreate,
    WorkspaceResponse,
    AuditLogResponse,
    FilterAssigneeResponse,
    TaskFilterOptionsResponse,
)


# Application logger
logger = logging.getLogger(__name__)


# Initialize database tables
Base.metadata.create_all(bind=engine)


# FastAPI application
app = FastAPI(
    title="SprintPulse SaaS API",
    openapi_url="/api/v1/openapi.json",
)


# CORS configuration
allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Authentication router
app.include_router(auth_router)

# WebSocket router
app.include_router(websocket_router)

# Task attachment router
app.include_router(attachments_router)

app.include_router(reports_router)

app.include_router(jobs_router)

# Secure authentication validation error handling
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    path = request.url.path.rstrip("/")
    # Prevent sensitive report tokens from appearing
    # in validation error responses.
    if (
        path.startswith("/api/v1/projects/")
        and "/reports/" in path
        and path.endswith("/download")
    ):
        errors = [
            {
                "loc": error["loc"],
                "msg": "Invalid report download input",
                "type": error["type"],
            }
            for error in exc.errors()
        ]

        return JSONResponse(
            status_code=422,
            content={"detail": errors},
            headers={"Cache-Control": "private, no-store"},
        )
    if path in (
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
    ):
        errors = [
            {
                "loc": error["loc"],
                "msg": (
                    error["msg"]
                    if (
                        path == "/api/v1/auth/register"
                        and tuple(error["loc"])
                        == ("body", "password")
                    )
                    else "Invalid authentication input"
                ),
                "type": error["type"],
            }
            for error in exc.errors()
        ]

        return JSONResponse(
            status_code=422,
            content={"detail": errors},
        )

    return await request_validation_exception_handler(
        request,
        exc,
    )


# Public health check
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "SprintPulse SaaS API",
    }


# Workspaces
@app.post(
    "/api/v1/workspaces",
    response_model=WorkspaceResponse,
    dependencies=[Depends(get_current_user)],
)
def create_workspace(
    ws: WorkspaceCreate,
    db: Session = Depends(get_db),
):
    workspace = Workspace(
        name=ws.name,
        slug=ws.slug,
    )

    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    return workspace


@app.get(
    "/api/v1/workspaces",
    response_model=List[WorkspaceResponse],
    dependencies=[Depends(get_current_user)],
)
def list_workspaces(
    db: Session = Depends(get_db),
):
    return db.query(Workspace).all()


# Projects
@app.post(
    "/api/v1/projects",
    response_model=ProjectResponse,
)
def create_project(
    proj: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    workspace = db.get(Workspace, proj.workspace_id)

    if workspace is None:
        raise HTTPException(
            status_code=404,
            detail="Workspace not found",
        )

    project = Project(
        name=proj.name,
        client_name=proj.client_name,
        description=proj.description,
        workspace_id=proj.workspace_id,
    )

    try:
        db.add(project)
        db.flush()

        membership = ProjectMember(
            project_id=project.id,
            user_id=current_user.id,
            role=ProjectRole.ADMIN.value,
        )

        db.add(membership)
        db.commit()
        db.refresh(project)

    except Exception:
        db.rollback()
        raise

    return ProjectResponse.model_validate(project).model_copy(
        update={"role": ProjectRole.ADMIN}
    )


@app.get(
    "/api/v1/projects",
    response_model=List[ProjectResponse],
)
def list_projects(
    workspace_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = (
        db.query(Project, ProjectMember.role)
        .join(
            ProjectMember,
            ProjectMember.project_id == Project.id,
        )
        .filter(
            ProjectMember.user_id == current_user.id,
            ProjectMember.role.in_(READ_ROLES),
        )
    )

    if workspace_id:
        query = query.filter(
            Project.workspace_id == workspace_id
        )

    results = query.all()

    return [
        ProjectResponse.model_validate(project).model_copy(
            update={"role": ProjectRole(role)}
        )
        for project, role in results
    ]


@app.delete(
    "/api/v1/projects/{project_id}",
    status_code=204,
    dependencies=[
        Depends(
            require_role(["ADMIN", "PROJECT_MANAGER"])
        )
    ],
)
def delete_project(
    project_id: str,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    try:
        db.delete(project)
        db.commit()

    except Exception:
        db.rollback()
        raise

    return Response(status_code=204)


# Project activity feed
@app.get(
    "/api/v1/projects/{project_id}/activity",
    response_model=List[AuditLogResponse],
    dependencies=[
        Depends(require_role(READ_ROLES))
    ],
)
def get_project_activity(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    activity = (
        db.query(AuditLog)
        .filter(
            AuditLog.project_id == project_id
        )
        .order_by(
            AuditLog.timestamp.desc(),
            AuditLog.id.desc(),
        )
        .limit(limit)
        .all()
    )

    return activity

def enqueue_task_assignment_email(
    task_id: str,
    assignee_id: str,
    assigner_id: str,
) -> None:
    """Publish an assignment notification to Celery."""

    if not env_bool("EMAIL_ENABLED"):
        return

    try:
        dispatch_task_assignment_email.delay(
            task_id,
            assignee_id,
            assigner_id,
        )

    except Exception:
        logger.exception(
            "Failed to enqueue assignment email for task %s",
            task_id,
        )

def validate_task_assignee(
    db: Session,
    project_id: str,
    assignee_id: Optional[str],
) -> None:
    """Ensure the assignee belongs to the task's project."""

    if assignee_id is None:
        return

    membership = (
        db.query(ProjectMember)
        .filter(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == assignee_id,
        )
        .first()
    )

    if membership is None:
        raise HTTPException(
            status_code=400,
            detail="Assignee must be a member of the project",
        )

# Tasks
@app.post(
    "/api/v1/tasks",
    response_model=TaskResponse,
)
def create_task(
    task_in: TaskCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_project_permission(
        db=db,
        project_id=task_in.project_id,
        user_id=current_user.id,
        allowed_roles=WRITE_ROLES,
    )

    validate_task_assignee(
        db,
        task_in.project_id,
        task_in.assignee_id,
    )

    task = Task(
        title=task_in.title,
        description=task_in.description,
        status=task_in.status,
        priority=task_in.priority,
        project_id=task_in.project_id,
        assignee_id=task_in.assignee_id,
        labels=task_in.labels,
        due_date=task_in.due_date,
    )

    try:
        db.add(task)

        # Generate the task ID before creating the audit log.
        db.flush()

        record_task_created(
            db=db,
            task=task,
            actor=current_user,
        )

        # Save both the task and audit log atomically.
        db.commit()

    except Exception:
        db.rollback()
        raise

    db.refresh(task)

    # Notify only when the new task has an assignee.
    if task.assignee_id is not None:
        background_tasks.add_task(
            enqueue_task_assignment_email,
            task.id,
            task.assignee_id,
            current_user.id,
        )

    return task


@app.get(
    "/api/v1/tasks",
    response_model=List[TaskResponse],
)
def list_tasks(
    project_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    priority: Optional[
        Literal["HIGH", "MEDIUM", "LOW"]
    ] = Query(None),

    assignee: Optional[str] = Query(None),

    labels: Optional[List[str]] = Query(None),

    due_date: Optional[
        Literal["overdue", "today", "upcoming"]
    ] = Query(None),
):
    query = (
        db.query(Task)
        .join(
            ProjectMember,
            ProjectMember.project_id == Task.project_id,
        )
        .options(selectinload(Task.subtasks))
        .filter(
            Task.deleted_at.is_(None),
            ProjectMember.user_id == current_user.id,
            ProjectMember.role.in_(READ_ROLES),
        )
    )

    if project_id:
        check_project_permission(
            db=db,
            project_id=project_id,
            user_id=current_user.id,
            allowed_roles=READ_ROLES,
        )

        query = query.filter(
            Task.project_id == project_id
        )

    query = apply_task_filters(
        query,
        current_user_id=current_user.id,
        priority=priority,
        assignee=assignee,
        labels=labels,
        due_date=due_date,
    )

    return query.all()

@app.get(
    "/api/v1/tasks/search",
    response_model=List[TaskSearchResponse],
)
def search_tasks(
    q: str = Query(..., min_length=1, max_length=200),
    project_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=100),
    highlight: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    priority: Optional[Literal["HIGH", "MEDIUM", "LOW"]] = Query(None),
    assignee: Optional[str] = Query(None),
    labels: Optional[List[str]] = Query(None),
    due_date: Optional[Literal["overdue", "today", "upcoming"]] = Query(None),
):
    """Search authorized, non-deleted tasks by relevance."""
    search_text = q.strip()
    if not search_text:
        return []

    if db.get_bind().dialect.name != "postgresql":
        raise HTTPException(
            status_code=501,
            detail="Full-text search requires PostgreSQL",
        )

    query = (
        db.query(Task)
        .join(ProjectMember, ProjectMember.project_id == Task.project_id)
        .options(selectinload(Task.subtasks))
        .filter(
            Task.deleted_at.is_(None),
            ProjectMember.user_id == current_user.id,
            ProjectMember.role.in_(READ_ROLES),
        )
    )

    if project_id:
        check_project_permission(
            db=db,
            project_id=project_id,
            user_id=current_user.id,
            allowed_roles=READ_ROLES,
        )
        query = query.filter(Task.project_id == project_id)

    query = apply_task_filters(
        query,
        current_user_id=current_user.id,
        priority=priority,
        assignee=assignee,
        labels=labels,
        due_date=due_date,
    )

    return search_task_results(query, search_text, limit, highlight)


@app.get(
    "/api/v1/tasks/filter-options",
    response_model=TaskFilterOptionsResponse,
)
def get_task_filter_options(
    project_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return filter options from authorized projects."""

    # Find projects accessible to the authenticated user.
    accessible_projects = (
        db.query(ProjectMember.project_id)
        .filter(
            ProjectMember.user_id == current_user.id,
            ProjectMember.role.in_(READ_ROLES),
        )
    )

    # Optionally restrict options to one project.
    if project_id:
        check_project_permission(
            db=db,
            project_id=project_id,
            user_id=current_user.id,
            allowed_roles=READ_ROLES,
        )

        accessible_projects = accessible_projects.filter(
            ProjectMember.project_id == project_id
        )

    # Retrieve members from accessible projects.
    assignees = (
        db.query(User.id, User.name)
        .join(
            ProjectMember,
            ProjectMember.user_id == User.id,
        )
        .filter(
            ProjectMember.project_id.in_(
                accessible_projects
            )
        )
        .distinct()
        .order_by(User.name.asc(), User.id.asc())
        .all()
    )

    # Retrieve labels from non-deleted tasks.
    task_labels = (
        db.query(Task.labels)
        .filter(
            Task.project_id.in_(
                accessible_projects
            ),
            Task.deleted_at.is_(None),
        )
        .all()
    )

    unique_labels = sorted({
        label
        for (labels,) in task_labels
        for label in (labels or [])
    })

    return TaskFilterOptionsResponse(
        current_user_id=current_user.id,
        assignees=[
            FilterAssigneeResponse(
                id=user_id,
                name=name,
            )
            for user_id, name in assignees
        ],
        labels=unique_labels,
    )

# Cursor-based pagination
@app.get(
    "/api/v1/projects/{project_id}/tasks",
    response_model=TaskPaginationResponse,
    dependencies=[
        Depends(require_role(READ_ROLES))
    ],
)
def list_project_tasks(
    project_id: str,
    cursor: Optional[str] = None,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    priority: Optional[
        Literal["HIGH", "MEDIUM", "LOW"]
    ] = Query(None),

    assignee: Optional[str] = Query(None),

    labels: Optional[List[str]] = Query(None),

    due_date: Optional[
        Literal["overdue", "today", "upcoming"]
    ] = Query(None),
):
    query = (
        db.query(Task)
        .options(joinedload(Task.subtasks))
        .filter(
            Task.project_id == project_id,
            Task.deleted_at.is_(None),
        )
    )

    query = apply_task_filters(
        query,
        current_user_id=current_user.id,
        priority=priority,
        assignee=assignee,
        labels=labels,
        due_date=due_date,
    )

    if cursor:
        query = query.filter(Task.id > cursor)

    tasks = (
        query.order_by(Task.id.asc())
        .limit(limit + 1)
        .all()
    )

    has_more = len(tasks) > limit
    items = tasks[:limit]

    return TaskPaginationResponse(
        items=items,
        next_cursor=items[-1].id if has_more else None,
        has_more=has_more,
    )



# Fresh task snapshot for concurrent description editing
@app.get("/api/v1/tasks/{task_id}/editing-context")
def get_task_editing_context(
    task_id: str,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = (
        db.query(Task)
        .options(selectinload(Task.subtasks))
        .filter(
            Task.id == task_id,
            Task.deleted_at.is_(None),
        )
        .first()
    )

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    check_project_permission(
        db=db,
        project_id=task.project_id,
        user_id=current_user.id,
        allowed_roles=READ_ROLES,
    )

    response.headers["Cache-Control"] = "no-store"

    return {
        "task": jsonable_encoder(
            TaskResponse.model_validate(
                task,
                from_attributes=True,
            )
        ),
        "current_user_id": current_user.id,
    }


def task_version_conflict(task: Task) -> HTTPException:
    """Return the latest task state when an edit conflicts."""

    return HTTPException(
        status_code=409,
        detail={
            "code": "TASK_VERSION_CONFLICT",
            "message": (
                "This task was modified by another user. "
                "Review the latest version before saving."
            ),
            "current_task": jsonable_encoder(
                TaskResponse.model_validate(
                    task,
                    from_attributes=True,
                )
            ),
        },
    )


# Update task with real-time WebSocket broadcasting
@app.patch(
    "/api/v1/tasks/{task_id}",
    response_model=TaskResponse,
)
async def update_task(
    task_id: str,
    task_up: TaskUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    def persist_task_update():
        task = (
            db.query(Task)
            .filter(
                Task.id == task_id,
                Task.deleted_at.is_(None),
            )
            .with_for_update()
            .first()
        )

        if task is None:
            raise HTTPException(
                status_code=404,
                detail="Task not found",
            )

        # Preserve existing role-based access control.
        check_project_permission(
            db=db,
            project_id=task.project_id,
            user_id=current_user.id,
            allowed_roles=WRITE_ROLES,
        )

        # Require the original client version for description edits.
        if task_up.description is not None and task_up.version is None:
            raise HTTPException(
                status_code=422,
                detail="Task version is required when editing a description.",
            )

        if task_up.version is not None and task_up.version != task.version:
            raise task_version_conflict(task)

        # Capture values before modifying the task.
        previous_values = get_task_snapshot(task)

        # Capture the original status for movement detection.
        previous_status = task.status
        previous_assignee_id = task.assignee_id

        event = None
        assignment_notification = None

        try:
            if task_up.title is not None:
                task.title = task_up.title

            if task_up.description is not None:
                task.description = task_up.description

            if task_up.status is not None:
                task.status = task_up.status

            if task_up.priority is not None:
                task.priority = task_up.priority

            if "assignee_id" in task_up.model_fields_set:
                validate_task_assignee(
                    db,
                    task.project_id,
                    task_up.assignee_id,
                )
                task.assignee_id = task_up.assignee_id

            if task_up.labels is not None:
                task.labels = task_up.labels

            if "due_date" in task_up.model_fields_set:
                task.due_date = task_up.due_date

            # Preserve existing audit logging.
            record_task_updated(
                db=db,
                task=task,
                actor=current_user,
                previous_values=previous_values,
            )

            # Flush changes to obtain the updated timestamp.
            db.flush()
            db.refresh(task)

            # Generate an event only when the task actually
            # moves from one Kanban column to another.
            if previous_status != task.status:
                event = jsonable_encoder({
                    "type": "TASK_MOVED",
                    "project_id": task.project_id,
                    "task_id": task.id,
                    "old_status": previous_status,
                    "new_status": task.status,
                    "updated_at": task.updated_at,
                    "actor_id": current_user.id,
                })

            # Serialize the response while the database
            # session is still active.
            response = TaskResponse.model_validate(task)

            # Prepare notification only for a new assignment.
            if (
                task.assignee_id is not None
                and task.assignee_id != previous_assignee_id
            ):
                assignment_notification = (
                    task.id,
                    task.assignee_id,
                    current_user.id,
                )

            # Save task and audit log atomically.
            db.commit()

        except StaleDataError:
            db.rollback()

            latest_task = (
                db.query(Task)
                .filter(
                    Task.id == task_id,
                    Task.deleted_at.is_(None),
                )
                .populate_existing()
                .first()
            )

            if latest_task is None:
                raise HTTPException(
                    status_code=404,
                    detail="Task not found",
                )

            check_project_permission(
                db=db,
                project_id=latest_task.project_id,
                user_id=current_user.id,
                allowed_roles=WRITE_ROLES,
            )

            raise task_version_conflict(latest_task)

        except Exception:
            db.rollback()
            raise

        return response, event, assignment_notification

    # Execute synchronous SQLAlchemy operations in a
    # worker thread to avoid blocking the event loop.
    response, event, assignment_notification = (
        await run_in_threadpool(
             persist_task_update
       )
    )

    # Schedule email publishing only after a successful commit.
    if assignment_notification is not None:
        background_tasks.add_task(
            enqueue_task_assignment_email,
            *assignment_notification,
        )

    # Broadcast only after the database commit succeeds.
    if event is not None:
        try:
            await manager.broadcast_to_project(
                project_id=event["project_id"],
                event=event,
            )

            logger.info(
                "TASK_MOVED broadcast: task=%s project=%s %s -> %s",
                event["task_id"],
                event["project_id"],
                event["old_status"],
                event["new_status"],
            )

        except Exception:
            # A WebSocket failure must not invalidate
            # an already committed database update.
            logger.exception(
                "Failed to broadcast TASK_MOVED for task %s",
                task_id,
            )

    return response


# Soft delete task
@app.delete(
    "/api/v1/tasks/{task_id}",
    status_code=204,
)
def delete_task(
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    check_project_permission(
        db=db,
        project_id=task.project_id,
        user_id=current_user.id,
        allowed_roles=WRITE_ROLES,
    )

    if task.deleted_at is None:
        task.deleted_at = datetime.now(
            timezone.utc
        ).replace(tzinfo=None)

        db.commit()

    return Response(status_code=204)


# Restore soft-deleted task
@app.post(
    "/api/v1/tasks/{task_id}/restore",
    response_model=TaskResponse,
)
def restore_task(
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    check_project_permission(
        db=db,
        project_id=task.project_id,
        user_id=current_user.id,
        allowed_roles=WRITE_ROLES,
    )

    if task.deleted_at is not None:
        task.deleted_at = None

        db.commit()
        db.refresh(task)

    return task


# Subtasks
@app.post(
    "/api/v1/tasks/{task_id}/subtasks",
    response_model=SubtaskResponse,
)
def create_subtask(
    task_id: str,
    subtask_in: SubtaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = (
        db.query(Task)
        .filter(
            Task.id == task_id,
            Task.deleted_at.is_(None),
        )
        .first()
    )

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    check_project_permission(
        db=db,
        project_id=task.project_id,
        user_id=current_user.id,
        allowed_roles=WRITE_ROLES,
    )

    subtask = Subtask(
        title=subtask_in.title,
        task_id=task_id,
        is_completed=False,
    )

    db.add(subtask)
    db.commit()
    db.refresh(subtask)

    return subtask


@app.patch(
    "/api/v1/subtasks/{subtask_id}",
    response_model=SubtaskResponse,
)
def update_subtask(
    subtask_id: str,
    subtask_up: SubtaskUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subtask = (
        db.query(Subtask)
        .options(joinedload(Subtask.task))
        .filter(
            Subtask.id == subtask_id,
            Subtask.task.has(
                Task.deleted_at.is_(None)
            ),
        )
        .first()
    )

    if subtask is None:
        raise HTTPException(
            status_code=404,
            detail="Subtask not found",
        )

    check_project_permission(
        db=db,
        project_id=subtask.task.project_id,
        user_id=current_user.id,
        allowed_roles=WRITE_ROLES,
    )

    subtask.is_completed = subtask_up.is_completed

    db.commit()
    db.refresh(subtask)

    return subtask
