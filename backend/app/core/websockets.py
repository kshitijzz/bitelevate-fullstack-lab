import asyncio
import logging

from typing import Any

from fastapi import WebSocket


logger = logging.getLogger(__name__)


class ConnectionManager:

    def __init__(self):
        self.active_connections: dict[
            str, set[WebSocket]
        ] = {}

        self._send_locks: dict[
            WebSocket, asyncio.Lock
        ] = {}

    async def connect(
        self,
        websocket: WebSocket,
        project_id: str,
        subprotocol: str | None = None,
    ) -> None:

        await websocket.accept(
            subprotocol=subprotocol
        )

        if project_id not in self.active_connections:
            self.active_connections[project_id] = set()

        self.active_connections[project_id].add(
            websocket
        )

        self._send_locks[websocket] = asyncio.Lock()

        logger.info(
            "Client connected to project %s",
            project_id,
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

        connections.discard(websocket)

        self._send_locks.pop(websocket, None)

        # Remove empty rooms.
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

    async def broadcast_to_project(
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


# Shared connection manager instance.
manager = ConnectionManager()