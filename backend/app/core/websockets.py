import asyncio
import logging

from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PresenceUser:
    id: str
    name: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
        }


class ConnectionManager:

    def __init__(self):
        self.active_connections: dict[
            str, set[WebSocket]
        ] = {}

        self._send_locks: dict[
            WebSocket, asyncio.Lock
        ] = {}

        self._connection_users: dict[
            WebSocket, PresenceUser
        ] = {}

        # Serialize connection lifecycle and presence updates.
        self._presence_lock = asyncio.Lock()

    def get_active_users(
        self,
        project_id: str,
    ) -> list[dict[str, str]]:

        users: dict[str, PresenceUser] = {}

        for websocket in self.active_connections.get(
            project_id,
            set(),
        ):
            user = self._connection_users.get(websocket)

            if user is not None:
                users[user.id] = user

        return [
            user.to_dict()
            for user in sorted(
                users.values(),
                key=lambda user: user.id,
            )
        ]

    async def connect(
        self,
        websocket: WebSocket,
        project_id: str,
        subprotocol: str | None = None,
        user: PresenceUser | None = None,
    ) -> None:

        await websocket.accept(
            subprotocol=subprotocol
        )

        async with self._presence_lock:

            previous_users = self.get_active_users(
                project_id
            )

            self.active_connections.setdefault(
                project_id,
                set(),
            ).add(websocket)

            self._send_locks[websocket] = asyncio.Lock()

            if user is not None:
                self._connection_users[websocket] = user

            logger.info(
                "Client connected to project %s",
                project_id,
            )

            # Preserve compatibility with existing
            # connection manager unit tests.
            if user is None:
                return

            try:
                await self.send_to_client(
                    websocket,
                    {
                        "type": "connection_established",
                        "project_id": project_id,
                    },
                )

            except Exception:
                self.disconnect(
                    websocket,
                    project_id,
                )
                raise

            already_present = any(
                active_user["id"] == user.id
                for active_user in previous_users
            )

            # Capture all currently registered users
            # before broadcasting the join event.
            announced_users = self.get_active_users(
                project_id
            )

            if not already_present:
                await self._broadcast(
                    project_id,
                    {
                        "type": "USER_JOINED",
                        "project_id": project_id,
                        "user": user.to_dict(),
                    },
                )

            await self._publish_presence(
                project_id,
                announced_users,
            )

    def disconnect(
        self,
        websocket: WebSocket,
        project_id: str,
    ) -> None:

        connections = self.active_connections.get(
            project_id
        )

        if connections is None:
            return

        if websocket not in connections:
            return

        connections.discard(websocket)

        self._send_locks.pop(websocket, None)
        self._connection_users.pop(websocket, None)

        if not connections:
            self.active_connections.pop(
                project_id,
                None,
            )

        logger.info(
            "Client disconnected from project %s",
            project_id,
        )

    async def send_to_client(
        self,
        websocket: WebSocket,
        event: dict[str, Any],
    ) -> None:

        lock = self._send_locks.get(websocket)

        if lock is None:
            return

        async with lock:
            await asyncio.wait_for(
                websocket.send_json(event),
                timeout=5,
            )

    async def _broadcast_to_client(
        self,
        websocket: WebSocket,
        project_id: str,
        event: dict[str, Any],
    ) -> None:

        try:
            await self.send_to_client(
                websocket,
                event,
            )

        except Exception:
            logger.warning(
                "Failed to send event to project %s",
                project_id,
                exc_info=True,
            )

            self.disconnect(
                websocket,
                project_id,
            )

            try:
                await asyncio.wait_for(
                    websocket.close(code=1011),
                    timeout=2,
                )

            except Exception:
                pass

    async def _broadcast(
        self,
        project_id: str,
        event: dict[str, Any],
    ) -> None:

        connections = list(
            self.active_connections.get(
                project_id,
                set(),
            )
        )

        if not connections:
            return

        await asyncio.gather(
            *(
                self._broadcast_to_client(
                    websocket,
                    project_id,
                    event,
                )
                for websocket in connections
            )
        )

    async def _publish_presence(
        self,
        project_id: str,
        previous_users: list[dict[str, str]],
    ) -> None:

        known_users = {
            user["id"]: user
            for user in previous_users
        }

        while True:

            users = self.get_active_users(
                project_id
            )

            current_users = {
                user["id"]: user
                for user in users
            }

            # Announce users whose final connection
            # has been removed.
            for user_id in (
                known_users.keys() - current_users.keys()
            ):
                await self._broadcast(
                    project_id,
                    {
                        "type": "USER_LEFT",
                        "project_id": project_id,
                        "user": known_users[user_id],
                    },
                )

            known_users = current_users

            # Publish the authoritative presence list.
            await self._broadcast(
                project_id,
                {
                    "type": "PRESENCE_SYNC",
                    "project_id": project_id,
                    "users": users,
                },
            )

            # Broadcasting may itself discover
            # another failed connection.
            if users == self.get_active_users(
                project_id
            ):
                break

    async def broadcast_to_project(
        self,
        project_id: str,
        event: dict[str, Any],
    ) -> None:

        async with self._presence_lock:

            previous_users = self.get_active_users(
                project_id
            )

            await self._broadcast(
                project_id,
                event,
            )

            if previous_users != self.get_active_users(
                project_id
            ):
                await self._publish_presence(
                    project_id,
                    previous_users,
                )

    async def disconnect_with_presence(
        self,
        websocket: WebSocket,
        project_id: str,
    ) -> None:

        async with self._presence_lock:

            if websocket not in self.active_connections.get(
                project_id,
                set(),
            ):
                return

            previous_users = self.get_active_users(
                project_id
            )

            self.disconnect(
                websocket,
                project_id,
            )

            await self._publish_presence(
                project_id,
                previous_users,
            )


# Shared connection manager instance.
manager = ConnectionManager()