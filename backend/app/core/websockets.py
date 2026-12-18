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

        # Track the task currently being edited
        # by each WebSocket connection.
        self._editing_tasks: dict[
            WebSocket, str
        ] = {}

        # Serialize connection lifecycle, presence,
        # and editing lock updates.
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

    def get_editing_locks(
        self,
        project_id: str,
    ) -> list[dict[str, Any]]:
        """Return all active editing locks in a project."""

        locks: dict[
            tuple[str, str], dict[str, Any]
        ] = {}

        for websocket in self.active_connections.get(
            project_id,
            set(),
        ):
            task_id = self._editing_tasks.get(
                websocket
            )

            user = self._connection_users.get(
                websocket
            )

            if task_id is None or user is None:
                continue

            # Deduplicate multiple tabs belonging
            # to the same user editing the same task.
            locks[(task_id, user.id)] = {
                "task_id": task_id,
                "user": user.to_dict(),
            }

        return [
            locks[key]
            for key in sorted(locks)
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

            previous_locks = self.get_editing_locks(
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
                previous_locks,
                force_presence=True,
                force_editing_sync=True,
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

        # Remove editing state associated with
        # the disconnected WebSocket.
        self._editing_tasks.pop(websocket, None)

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
        previous_locks: list[dict[str, Any]],
        *,
        force_presence: bool = False,
        force_editing_sync: bool = False,
    ) -> None:
        """Publish presence and editing state until stable."""

        known_users = {
            user["id"]: user
            for user in previous_users
        }

        known_locks = {
            (lock["task_id"], lock["user"]["id"]): lock
            for lock in previous_locks
        }

        while True:

            users = self.get_active_users(
                project_id
            )

            locks = self.get_editing_locks(
                project_id
            )

            current_users = {
                user["id"]: user
                for user in users
            }

            current_locks = {
                (
                    lock["task_id"],
                    lock["user"]["id"],
                ): lock
                for lock in locks
            }

            # Announce users whose final connection
            # has been removed.
            for user_id in sorted(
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

            # Announce editing locks that were released.
            for key in sorted(
                known_locks.keys() - current_locks.keys()
            ):
                lock = known_locks[key]

                await self._broadcast(
                    project_id,
                    {
                        "type": "TASK_EDIT_UNLOCKED",
                        "project_id": project_id,
                        "task_id": lock["task_id"],
                        "user": lock["user"],
                    },
                )

            # Announce newly acquired editing locks.
            for key in sorted(
                current_locks.keys() - known_locks.keys()
            ):
                lock = current_locks[key]

                await self._broadcast(
                    project_id,
                    {
                        "type": "TASK_EDIT_LOCKED",
                        "project_id": project_id,
                        "task_id": lock["task_id"],
                        "user": lock["user"],
                    },
                )

            # Publish the authoritative presence list.
            if (
                force_presence
                or known_users != current_users
            ):
                await self._broadcast(
                    project_id,
                    {
                        "type": "PRESENCE_SYNC",
                        "project_id": project_id,
                        "users": users,
                    },
                )

            # Publish the authoritative editing lock list.
            if (
                force_editing_sync
                or known_locks != current_locks
            ):
                await self._broadcast(
                    project_id,
                    {
                        "type": "TASK_EDIT_LOCKS_SYNC",
                        "project_id": project_id,
                        "locks": locks,
                    },
                )

            known_users = current_users
            known_locks = current_locks

            force_presence = False
            force_editing_sync = False

            # Broadcasting may itself discover another
            # failed connection. Repeat until both
            # presence and editing state are stable.
            if (
                users == self.get_active_users(project_id)
                and locks == self.get_editing_locks(project_id)
            ):
                break

    async def start_editing(
        self,
        websocket: WebSocket,
        project_id: str,
        task_id: str,
    ) -> None:
        """Register a connection as editing a task."""

        async with self._presence_lock:

            if websocket not in self.active_connections.get(
                project_id,
                set(),
            ):
                return

            user = self._connection_users.get(
                websocket
            )

            if user is None:
                return

            # Ignore duplicate editing announcements.
            if self._editing_tasks.get(websocket) == task_id:
                return

            previous_users = self.get_active_users(
                project_id
            )

            previous_locks = self.get_editing_locks(
                project_id
            )

            # A connection can edit one task at a time.
            # Switching tasks releases its previous lock.
            self._editing_tasks[websocket] = task_id

            logger.info(
                "User %s started editing task %s in project %s",
                user.id,
                task_id,
                project_id,
            )

            await self._publish_presence(
                project_id,
                previous_users,
                previous_locks,
            )

    async def stop_editing(
        self,
        websocket: WebSocket,
        project_id: str,
        task_id: str,
    ) -> None:
        """Release a connection's editing lock."""

        async with self._presence_lock:

            if websocket not in self.active_connections.get(
                project_id,
                set(),
            ):
                return

            # Ignore stale or unrelated unlock requests.
            if self._editing_tasks.get(websocket) != task_id:
                return

            previous_users = self.get_active_users(
                project_id
            )

            previous_locks = self.get_editing_locks(
                project_id
            )

            self._editing_tasks.pop(
                websocket,
                None,
            )

            logger.info(
                "Editing stopped for task %s in project %s",
                task_id,
                project_id,
            )

            await self._publish_presence(
                project_id,
                previous_users,
                previous_locks,
            )

    async def broadcast_to_project(
        self,
        project_id: str,
        event: dict[str, Any],
    ) -> None:

        async with self._presence_lock:

            previous_users = self.get_active_users(
                project_id
            )

            previous_locks = self.get_editing_locks(
                project_id
            )

            await self._broadcast(
                project_id,
                event,
            )

            # Detect both presence changes and editing
            # lock changes caused by failed connections.
            if (
                previous_users
                != self.get_active_users(project_id)
                or previous_locks
                != self.get_editing_locks(project_id)
            ):
                await self._publish_presence(
                    project_id,
                    previous_users,
                    previous_locks,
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

            previous_locks = self.get_editing_locks(
                project_id
            )

            self.disconnect(
                websocket,
                project_id,
            )

            await self._publish_presence(
                project_id,
                previous_users,
                previous_locks,
                force_presence=True,
            )


# Shared connection manager instance.
manager = ConnectionManager()