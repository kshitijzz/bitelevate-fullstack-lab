from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional, List
from datetime import datetime
from app.models import TaskStatus


class WorkspaceCreate(BaseModel):
    name: str
    slug: str


class WorkspaceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    slug: str
    created_at: datetime


class ProjectCreate(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    client_name: str
    description: Optional[str] = None
    workspace_id: str


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    client_name: str
    description: Optional[str]
    workspace_id: str
    created_at: datetime


class TaskCreate(BaseModel):
    title: str
    description: Optional[str] = None
    status: TaskStatus = TaskStatus.TODO
    project_id: str
    priority: str = "MEDIUM"

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, value):
        if isinstance(value, str):
            return value.upper()
        return value


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[TaskStatus] = None
    priority: Optional[str] = None

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, value):
        if isinstance(value, str):
            return value.upper()
        return value


# Subtask creation schema
class SubtaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value


# Subtask completion update schema
class SubtaskUpdate(BaseModel):
    is_completed: bool


# Subtask response schema
class SubtaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    is_completed: bool
    task_id: str


# Task response with nested subtasks
class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: Optional[str]
    status: TaskStatus
    project_id: str
    created_at: datetime
    updated_at: datetime
    priority: str

    subtasks: List[SubtaskResponse] = Field(
        default_factory=list
    )


# Cursor-based pagination response
class TaskPaginationResponse(BaseModel):
    items: List[TaskResponse]
    next_cursor: Optional[str] = None
    has_more: bool