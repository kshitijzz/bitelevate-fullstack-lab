import logging
from pathlib import PurePosixPath
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    check_project_permission,
    READ_ROLES,
    WRITE_ROLES,
)
from app.core import storage
from app.database import get_db
from app.models import Task, TaskAttachment, User
from app.schemas import TaskAttachmentResponse


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/tasks",
    tags=["Attachments"],
)


def get_authorized_task(
    task_id: str,
    user: User,
    db: Session,
    allowed_roles,
) -> Task:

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
        user_id=user.id,
        allowed_roles=allowed_roles,
    )

    return task


@router.post(
    "/{task_id}/attachments",
    response_model=TaskAttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_attachment(
    task_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = get_authorized_task(
        task_id,
        current_user,
        db,
        WRITE_ROLES,
    )

    size_bytes, content_type = storage.validate_file(file)

    filename = PurePosixPath(
        (file.filename or "attachment").replace("\\", "/")
    ).name

    filename = "".join(
        char for char in filename
        if char.isprintable()
    ).strip()[:255] or "attachment"

    object_key = storage.generate_object_key(
        task.id,
        content_type,
    )

    # Upload the actual file to S3 / MinIO.
    try:
        storage.upload_file(
            file=file.file,
            object_key=object_key,
            content_type=content_type,
            size_bytes=size_bytes,
        )

    except (BotoCoreError, ClientError):
        logger.exception("Attachment upload failed")

        raise HTTPException(
            status_code=503,
            detail="File storage is temporarily unavailable",
        )

    # Store attachment metadata in PostgreSQL.
    attachment = TaskAttachment(
        task_id=task.id,
        uploaded_by=current_user.id,
        filename=filename,
        object_key=object_key,
        content_type=content_type,
        size_bytes=size_bytes,
    )

    try:
        db.add(attachment)
        db.flush()

        response = TaskAttachmentResponse.model_validate(
            attachment
        )

        db.commit()

    except SQLAlchemyError:
        db.rollback()

        # Prevent orphaned files if database insertion fails.
        try:
            storage.delete_file(object_key)
        except (BotoCoreError, ClientError):
            logger.exception(
                "Failed to clean up object: %s",
                object_key,
            )

        logger.exception("Attachment metadata insertion failed")

        raise HTTPException(
            status_code=500,
            detail="Could not save attachment metadata",
        )

    return response


@router.get(
    "/{task_id}/attachments",
    response_model=list[TaskAttachmentResponse],
)
def list_attachments(
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    get_authorized_task(
        task_id,
        current_user,
        db,
        READ_ROLES,
    )

    return (
        db.query(TaskAttachment)
        .filter(TaskAttachment.task_id == task_id)
        .order_by(
            TaskAttachment.created_at.desc(),
            TaskAttachment.id.desc(),
        )
        .all()
    )


@router.get(
    "/{task_id}/attachments/{attachment_id}/download",
)
def download_attachment(
    task_id: str,
    attachment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    get_authorized_task(
        task_id,
        current_user,
        db,
        READ_ROLES,
    )

    attachment = (
        db.query(TaskAttachment)
        .filter(
            TaskAttachment.id == attachment_id,
            TaskAttachment.task_id == task_id,
        )
        .first()
    )

    if attachment is None:
        raise HTTPException(
            status_code=404,
            detail="Attachment not found",
        )

    try:
        result = storage.download_file(
            attachment.object_key
        )

    except (BotoCoreError, ClientError):
        logger.exception("Attachment download failed")

        raise HTTPException(
            status_code=503,
            detail="File storage is temporarily unavailable",
        )

    body = result["Body"]

    def stream_file():
        try:
            yield from body.iter_chunks(
                chunk_size=64 * 1024
            )
        finally:
            body.close()

    encoded_filename = quote(
        attachment.filename,
        safe="",
    )

    return StreamingResponse(
        stream_file(),
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{encoded_filename}"
            ),
            "Content-Length": str(
                result["ContentLength"]
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )