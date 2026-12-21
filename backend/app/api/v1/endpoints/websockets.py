import os
import json
import logging

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    WebSocketException,
    status,
)

from fastapi.concurrency import run_in_threadpool
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, Task
from app.core.security import decode_access_token
from app.core.websockets import (
    manager,
    PresenceUser,
)

from app.api.deps import (
    check_project_permission,
    READ_ROLES,
    WRITE_ROLES,
)


router = APIRouter(tags=["WebSockets"])

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WebSocketAuthContext:
    user: PresenceUser
    subprotocol: str | None


def authenticate_websocket(
    websocket: WebSocket,
    project_id: str,
    db: Session = Depends(get_db),
) -> WebSocketAuthContext:

    try:
        # CORS middleware does not protect
        # WebSocket connections.
        origin = websocket.headers.get("origin")

        allowed_origins = {
            value.strip()
            for value in os.getenv(
                "FRONTEND_ORIGINS",
                "http://localhost:3000,"
                "http://127.0.0.1:3000",
            ).split(",")
            if value.strip()
        }

        if origin and origin not in allowed_origins:
            raise WebSocketException(
                code=status.WS_1008_POLICY_VIOLATION
            )

        token = None
        selected_subprotocol = None

        # Method 1: Authorization header.
        authorization = websocket.headers.get(
            "authorization"
        )

        if authorization:
            scheme, _, credentials = (
                authorization.partition(" ")
            )

            if scheme.lower() == "bearer":
                token = credentials.strip()

        # Method 2: WebSocket subprotocol.
        if not token:
            protocols = websocket.scope.get(
                "subprotocols",
                [],
            )

            if (
                len(protocols) == 2
                and protocols[0] == "bearer"
            ):
                token = protocols[1]
                selected_subprotocol = "bearer"

        # Method 3: HttpOnly access cookie.
        if not token:
            if not origin or origin not in allowed_origins:
                raise WebSocketException(
                    code=status.WS_1008_POLICY_VIOLATION
                )

            token = websocket.cookies.get("access_token")

        # Reject unauthenticated connections.
        if not token:
            raise WebSocketException(
                code=status.WS_1008_POLICY_VIOLATION
            )

        # Validate the JWT access token.
        payload = decode_access_token(token)

        if payload is None:
            raise WebSocketException(
                code=status.WS_1008_POLICY_VIOLATION
            )

        user_id = payload.get("sub")

        user = db.get(User, user_id)

        if user is None:
            raise WebSocketException(
                code=status.WS_1008_POLICY_VIOLATION
            )

        # Verify project-level access.
        try:
            check_project_permission(
                db=db,
                project_id=project_id,
                user_id=user.id,
                allowed_roles=READ_ROLES,
            )

        except HTTPException as exc:
            raise WebSocketException(
                code=status.WS_1008_POLICY_VIOLATION
            ) from exc

        return WebSocketAuthContext(
            user=PresenceUser(
                id=str(user.id),
                name=user.name,
            ),
            subprotocol=selected_subprotocol,
        )

    finally:
        # Do not hold a database session open
        # for the entire WebSocket connection.
        db.close()


def validate_task_edit_permission(
    websocket: WebSocket,
    project_id: str,
    task_id: str,
    user_id: str,
) -> None:
    """Validate task existence and editing permissions."""

    # Respect dependency overrides used by
    # the existing regression test database.
    dependency_overrides = getattr(
        websocket.app,
        "dependency_overrides",
        {},
    )

    db_provider = dependency_overrides.get(
        get_db,
        get_db,
    )

    db_generator = db_provider()

    try:
        db = next(db_generator)

        # Only users with write permissions
        # can announce editing sessions.
        check_project_permission(
            db=db,
            project_id=project_id,
            user_id=user_id,
            allowed_roles=WRITE_ROLES,
        )

        # Ensure the task belongs to this project
        # and has not been soft-deleted.
        task = (
            db.query(Task)
            .filter(
                Task.id == task_id,
                Task.project_id == project_id,
                Task.deleted_at.is_(None),
            )
            .first()
        )

        if task is None:
            raise HTTPException(
                status_code=404,
                detail="Task not found in this project",
            )

    finally:
        db_generator.close()


async def send_editing_error(
    websocket: WebSocket,
    project_id: str,
    code: str,
    message: str,
) -> None:

    await manager.send_to_client(
        websocket,
        {
            "type": "TASK_EDIT_ERROR",
            "project_id": project_id,
            "code": code,
            "message": message,
        },
    )


@router.websocket("/ws/projects/{project_id}")
async def project_websocket(
    websocket: WebSocket,
    project_id: str,
    auth: WebSocketAuthContext = Depends(
        authenticate_websocket
    ),
):

    try:
        await manager.connect(
            websocket=websocket,
            project_id=project_id,
            subprotocol=auth.subprotocol,
            user=auth.user,
        )

        while True:
            message = await websocket.receive_text()

            # Preserve existing heartbeat functionality.
            if message == "ping":
                await manager.send_to_client(
                    websocket,
                    {"type": "pong"},
                )
                continue

            # Reject excessively large editing messages.
            if len(message) > 4096:
                await send_editing_error(
                    websocket,
                    project_id,
                    "MESSAGE_TOO_LARGE",
                    "WebSocket message is too large",
                )
                continue

            # Safely parse incoming JSON messages.
            try:
                event = json.loads(message)

            except (json.JSONDecodeError, RecursionError):
                await send_editing_error(
                    websocket,
                    project_id,
                    "INVALID_JSON",
                    "Invalid WebSocket message",
                )
                continue

            if not isinstance(event, dict):
                await send_editing_error(
                    websocket,
                    project_id,
                    "INVALID_MESSAGE",
                    "Expected a JSON object",
                )
                continue

            event_type = event.get("type")

            # Only accept supported editing events.
            if event_type not in (
                "USER_EDITING_TASK",
                "USER_STOPPED_EDITING_TASK",
            ):
                await send_editing_error(
                    websocket,
                    project_id,
                    "UNSUPPORTED_EVENT",
                    "Unsupported WebSocket event",
                )
                continue

            task_id = event.get("task_id")

            # Validate the task identifier.
            if (
                not isinstance(task_id, str)
                or not task_id.strip()
                or len(task_id) > 128
            ):
                await send_editing_error(
                    websocket,
                    project_id,
                    "INVALID_TASK_ID",
                    "A valid task ID is required",
                )
                continue

            # Never trust a client-supplied project ID.
            if (
                "project_id" in event
                and event["project_id"] != project_id
            ):
                await send_editing_error(
                    websocket,
                    project_id,
                    "PROJECT_MISMATCH",
                    "Task editing must use the connected project",
                )
                continue

            # Handle editing completion.
            if event_type == "USER_STOPPED_EDITING_TASK":

                await manager.stop_editing(
                    websocket=websocket,
                    project_id=project_id,
                    task_id=task_id,
                )

                continue

            # Validate permissions before acquiring a lock.
            # Run synchronous database operations outside
            # the asynchronous WebSocket event loop.
            try:
                await run_in_threadpool(
                    validate_task_edit_permission,
                    websocket,
                    project_id,
                    task_id,
                    auth.user.id,
                )

            except HTTPException as exc:

                error_code = (
                    "TASK_NOT_FOUND"
                    if exc.status_code == 404
                    else "EDIT_PERMISSION_DENIED"
                )

                await send_editing_error(
                    websocket,
                    project_id,
                    error_code,
                    str(exc.detail),
                )

                continue

            except Exception:

                logger.exception(
                    "Failed to validate editing permission "
                    "for task %s in project %s",
                    task_id,
                    project_id,
                )

                await send_editing_error(
                    websocket,
                    project_id,
                    "EDIT_VALIDATION_FAILED",
                    "Unable to validate editing permissions",
                )

                continue

            # Register the authenticated user's editing lock.
            # The manager broadcasts TASK_EDIT_LOCKED.
            await manager.start_editing(
                websocket=websocket,
                project_id=project_id,
                task_id=task_id,
            )

    except WebSocketDisconnect:
        pass

    finally:
        # Automatically release editing locks and
        # update presence when a client disconnects.
        await manager.disconnect_with_presence(
            websocket=websocket,
            project_id=project_id,
        )