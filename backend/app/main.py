import os

from typing import List, Optional

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from sqlalchemy import create_engine
from sqlalchemy.orm import (
    sessionmaker,
    Session,
    selectinload,
    joinedload
)

from app.models import (
    Base,
    Workspace,
    Project,
    Task,
    TaskStatus,
    Subtask,
)

from app.schemas import (
    WorkspaceCreate,
    WorkspaceResponse,
    ProjectCreate,
    ProjectResponse,
    TaskCreate,
    TaskUpdate,
    TaskResponse,
    TaskPaginationResponse,
    SubtaskCreate,
    SubtaskUpdate,
    SubtaskResponse,
)


# Database configuration
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./sprintpulse.db"
)

connect_args = (
    {"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    echo=False
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base.metadata.create_all(bind=engine)


# FastAPI application
app = FastAPI(
    title="SprintPulse SaaS API",
    openapi_url="/api/v1/openapi.json"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Database dependency
def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


# Health
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "SprintPulse SaaS API"
    }


# Workspaces
@app.post(
    "/api/v1/workspaces",
    response_model=WorkspaceResponse
)
def create_workspace(
    ws: WorkspaceCreate,
    db: Session = Depends(get_db)
):
    workspace = Workspace(
        name=ws.name,
        slug=ws.slug
    )

    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    return workspace


@app.get(
    "/api/v1/workspaces",
    response_model=List[WorkspaceResponse]
)
def list_workspaces(db: Session = Depends(get_db)):
    return db.query(Workspace).all()


# Projects
@app.post(
    "/api/v1/projects",
    response_model=ProjectResponse
)
def create_project(
    proj: ProjectCreate,
    db: Session = Depends(get_db)
):
    project = Project(
        name=proj.name,
        client_name=proj.client_name,
        description=proj.description,
        workspace_id=proj.workspace_id
    )

    db.add(project)
    db.commit()
    db.refresh(project)

    return project


@app.get(
    "/api/v1/projects",
    response_model=List[ProjectResponse]
)
def list_projects(
    workspace_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    query = db.query(Project)

    if workspace_id:
        query = query.filter(
            Project.workspace_id == workspace_id
        )

    return query.all()


# Tasks
@app.post(
    "/api/v1/tasks",
    response_model=TaskResponse
)
def create_task(
    task_in: TaskCreate,
    db: Session = Depends(get_db)
):
    task = Task(
        title=task_in.title,
        description=task_in.description,
        status=task_in.status,
        priority=task_in.priority,
        project_id=task_in.project_id
    )

    db.add(task)
    db.commit()
    db.refresh(task)

    return task


# Existing endpoint - backward compatibility
@app.get(
    "/api/v1/tasks",
    response_model=List[TaskResponse]
)
def list_tasks(
    project_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    query = db.query(Task).options(
        selectinload(Task.subtasks)
    )

    if project_id:
        query = query.filter(
            Task.project_id == project_id
        )

    return query.all()


# Optimized cursor-based project task pagination
@app.get(
    "/api/v1/projects/{project_id}/tasks",
    response_model=TaskPaginationResponse
)
def list_project_tasks(
    project_id: str,
    cursor: Optional[str] = None,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    # Fetch tasks and their subtasks using joined eager loading.
    query = (
        db.query(Task)
        .options(joinedload(Task.subtasks))
        .filter(Task.project_id == project_id)
    )

    # Apply cursor filtering.
    if cursor:
        query = query.filter(
            Task.id > cursor
        )

    # Fetch one extra task to determine whether
    # another page exists.
    tasks = (
        query
        .order_by(Task.id.asc())
        .limit(limit + 1)
        .all()
    )

    has_more = len(tasks) > limit

    items = tasks[:limit]

    next_cursor = (
        items[-1].id
        if has_more and items
        else None
    )

    return TaskPaginationResponse(
        items=items,
        next_cursor=next_cursor,
        has_more=has_more
    )


# Update task
@app.patch(
    "/api/v1/tasks/{task_id}",
    response_model=TaskResponse
)
def update_task(
    task_id: str,
    task_up: TaskUpdate,
    db: Session = Depends(get_db)
):
    task = (
        db.query(Task)
        .filter(Task.id == task_id)
        .first()
    )

    if not task:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    if task_up.title is not None:
        task.title = task_up.title

    if task_up.description is not None:
        task.description = task_up.description

    if task_up.status is not None:
        task.status = task_up.status

    if task_up.priority is not None:
        task.priority = task_up.priority

    db.commit()
    db.refresh(task)

    return task


# Create a subtask under an existing task
@app.post(
    "/api/v1/tasks/{task_id}/subtasks",
    response_model=SubtaskResponse
)
def create_subtask(
    task_id: str,
    subtask_in: SubtaskCreate,
    db: Session = Depends(get_db)
):
    task = (
        db.query(Task)
        .filter(Task.id == task_id)
        .first()
    )

    if not task:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    subtask = Subtask(
        title=subtask_in.title,
        task_id=task_id,
        is_completed=False
    )

    db.add(subtask)
    db.commit()
    db.refresh(subtask)

    return subtask


# Update subtask completion status
@app.patch(
    "/api/v1/subtasks/{subtask_id}",
    response_model=SubtaskResponse
)
def update_subtask(
    subtask_id: str,
    subtask_up: SubtaskUpdate,
    db: Session = Depends(get_db)
):
    subtask = (
        db.query(Subtask)
        .filter(Subtask.id == subtask_id)
        .first()
    )

    if not subtask:
        raise HTTPException(
            status_code=404,
            detail="Subtask not found"
        )

    subtask.is_completed = subtask_up.is_completed

    db.commit()
    db.refresh(subtask)

    return subtask