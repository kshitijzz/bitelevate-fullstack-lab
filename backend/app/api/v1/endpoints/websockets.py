
import os

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    WebSocketException,
    status,
)

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.core.security import decode_access_token
from app.core.websockets import (
    manager,
    PresenceUser,
)

from app.api.deps import (
    check_project_permission,
    READ_ROLES,
)


router = APIRouter(tags=["WebSockets"])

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
        # Supports Python clients and testing tools.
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
        # Browser WebSocket APIs cannot set
        # arbitrary Authorization headers.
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
        # Supports the Next.js browser frontend
        # without exposing JWT tokens to JavaScript.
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

            # Clients can only send heartbeat messages.
            if message == "ping":
                await manager.send_to_client(
                    websocket,
                    {"type": "pong"},
                )

    except WebSocketDisconnect:
        pass

    finally:
        await manager.disconnect_with_presence(
            websocket=websocket,
            project_id=project_id,
        )