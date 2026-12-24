from datetime import timezone
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    EmailStr,
    SecretStr,
)

from typing import Optional, List


from datetime import date, datetime

from app.models import TaskStatus, ProjectRole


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

    role: Optional[ProjectRole] = None


class TaskCreate(BaseModel):
    title: str
    description: Optional[str] = None
    status: TaskStatus = TaskStatus.TODO
    project_id: str
    priority: str = "MEDIUM"
    assignee_id: Optional[str] = None
    labels: List[str] = Field(default_factory=list)
    due_date: Optional[date] = None

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, value: str) -> str:
        value = value.strip().upper()

        if value not in {"HIGH", "MEDIUM", "LOW"}:
            raise ValueError("Invalid task priority")

        return value


    @field_validator("labels")
    @classmethod
    def normalize_labels(cls, values: List[str]) -> List[str]:
        return list(dict.fromkeys(
            value.strip().lower()
            for value in values
            if value.strip()
        ))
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
    assignee_id: Optional[str] = None
    labels: Optional[List[str]] = None
    due_date: Optional[date] = None
    # Version of the task when the client started editing.
    version: Optional[int] = Field(
        default=None,
        ge=1,
        strict=True,
    )
    @field_validator("priority")
    @classmethod
    def validate_priority(
        cls,
        value: Optional[str],
    ) -> Optional[str]:

        if value is None:
            return None

        value = value.strip().upper()

        if value not in {"HIGH", "MEDIUM", "LOW"}:
            raise ValueError("Invalid task priority")

        return value


    @field_validator("labels")
    @classmethod
    def normalize_labels(
        cls,
        values: Optional[List[str]],
    ) -> Optional[List[str]]:

        if values is None:
            return None

        return list(dict.fromkeys(
            value.strip().lower()
            for value in values
            if value.strip()
        ))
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

    # Current database version
    version: int
    assignee_id: Optional[str] = None
    labels: List[str] = Field(default_factory=list)
    due_date: Optional[date] = None
    subtasks: List[SubtaskResponse] = Field(
        default_factory=list
    )


# Cursor-based pagination response
class TaskPaginationResponse(BaseModel):
    items: List[TaskResponse]
    next_cursor: Optional[str] = None
    has_more: bool


# User registration schema
class UserRegister(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: SecretStr

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        email = value.lower()

        if len(email) > 255:
            raise ValueError("Email is too long")

        return email

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        password = value.get_secret_value()

        if len(password) < 8:
            raise ValueError(
                "Password must contain at least 8 characters"
            )

        if len(password.encode("utf-8")) > 72:
            raise ValueError(
                "Password must not exceed 72 bytes"
            )

        if "\x00" in password:
            raise ValueError(
                "Password must not contain null characters"
            )

        if not any(char.isdigit() for char in password):
            raise ValueError(
                "Password must contain at least one number"
            )

        if not any(
            not char.isalnum() and not char.isspace()
            for char in password
        ):
            raise ValueError(
                "Password must contain at least one symbol"
            )

        return value


# Safe user response schema
class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: EmailStr
    created_at: datetime


# User login schema
class UserLogin(BaseModel):
    email: EmailStr
    password: SecretStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return value.lower()


# JWT access token response
class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

# Audit log response schema
class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    action: str
    entity_type: str
    entity_id: str
    entity_name: str
    project_id: str
    actor_id: Optional[str] = None
    actor_name: str
    old_value: Optional[dict[str, Any]] = None
    new_value: Optional[dict[str, Any]] = None
    timestamp: datetime

    @field_validator("timestamp")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)

        return value.astimezone(timezone.utc)

class FilterAssigneeResponse(BaseModel):
    id: str
    name: str


class TaskFilterOptionsResponse(BaseModel):
    current_user_id: str

    assignees: List[FilterAssigneeResponse] = Field(
        default_factory=list
    )

    labels: List[str] = Field(
        default_factory=list
    )

class TaskAttachmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    uploaded_by: Optional[str] = None
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime

class TaskAttachmentDownloadResponse(BaseModel):
    url: str
    expires_in: int = Field(gt=0, le=900)