import asyncio

from unittest.mock import AsyncMock

from app.core.websockets import (
    ConnectionManager,
    PresenceUser,
)


def create_socket():
    return AsyncMock()


def get_events(socket, event_type):
    return [
        call.args[0]
        for call in socket.send_json.call_args_list
        if call.args[0]["type"] == event_type
    ]


def test_user_presence_on_connect():

    async def scenario():
        manager = ConnectionManager()
        socket = create_socket()

        user = PresenceUser(
            id="user-1",
            name="Kshitiz Sharma",
        )

        await manager.connect(
            socket,
            "project-1",
            user=user,
        )

        assert manager.get_active_users(
            "project-1"
        ) == [user.to_dict()]

        joined_events = get_events(
            socket,
            "USER_JOINED",
        )

        assert len(joined_events) == 1
        assert joined_events[0]["user"] == user.to_dict()

        sync_events = get_events(
            socket,
            "PRESENCE_SYNC",
        )

        assert sync_events[-1]["users"] == [
            user.to_dict()
        ]

    asyncio.run(scenario())


def test_user_presence_disconnect_cleanup():

    async def scenario():
        manager = ConnectionManager()

        socket1 = create_socket()
        socket2 = create_socket()

        user1 = PresenceUser(
            id="user-1",
            name="Kshitiz Sharma",
        )

        user2 = PresenceUser(
            id="user-2",
            name="Rahul Test",
        )

        await manager.connect(
            socket1,
            "project-1",
            user=user1,
        )

        await manager.connect(
            socket2,
            "project-1",
            user=user2,
        )

        assert len(
            manager.get_active_users("project-1")
        ) == 2

        await manager.disconnect_with_presence(
            socket2,
            "project-1",
        )

        assert manager.get_active_users(
            "project-1"
        ) == [user1.to_dict()]

        assert socket2 not in manager._connection_users
        assert socket2 not in manager._send_locks

        left_events = get_events(
            socket1,
            "USER_LEFT",
        )

        assert len(left_events) == 1
        assert left_events[0]["user"] == user2.to_dict()

        sync_events = get_events(
            socket1,
            "PRESENCE_SYNC",
        )

        assert sync_events[-1]["users"] == [
            user1.to_dict()
        ]

    asyncio.run(scenario())


def test_multiple_tabs_same_user():

    async def scenario():
        manager = ConnectionManager()

        socket1 = create_socket()
        socket2 = create_socket()

        user = PresenceUser(
            id="user-1",
            name="Kshitiz Sharma",
        )

        await manager.connect(
            socket1,
            "project-1",
            user=user,
        )

        await manager.connect(
            socket2,
            "project-1",
            user=user,
        )

        assert len(
            manager.get_active_users("project-1")
        ) == 1

        assert len(
            manager.active_connections["project-1"]
        ) == 2

        assert len(
            get_events(socket1, "USER_JOINED")
        ) == 1

        await manager.disconnect_with_presence(
            socket2,
            "project-1",
        )

        assert manager.get_active_users(
            "project-1"
        ) == [user.to_dict()]

        assert get_events(
            socket1,
            "USER_LEFT",
        ) == []

        await manager.disconnect_with_presence(
            socket1,
            "project-1",
        )

        assert manager.get_active_users(
            "project-1"
        ) == []

    asyncio.run(scenario())


def test_empty_project_room_cleanup():

    async def scenario():
        manager = ConnectionManager()
        socket = create_socket()

        user = PresenceUser(
            id="user-1",
            name="Kshitiz Sharma",
        )

        await manager.connect(
            socket,
            "project-1",
            user=user,
        )

        await manager.disconnect_with_presence(
            socket,
            "project-1",
        )

        assert "project-1" not in manager.active_connections

        assert manager._connection_users == {}
        assert manager._send_locks == {}

        assert manager.get_active_users(
            "project-1"
        ) == []

    asyncio.run(scenario())


def test_presence_isolated_between_projects():

    async def scenario():
        manager = ConnectionManager()

        socket1 = create_socket()
        socket2 = create_socket()

        user1 = PresenceUser(
            id="user-1",
            name="Kshitiz Sharma",
        )

        user2 = PresenceUser(
            id="user-2",
            name="Rahul Test",
        )

        await manager.connect(
            socket1,
            "project-1",
            user=user1,
        )

        await manager.connect(
            socket2,
            "project-2",
            user=user2,
        )

        assert manager.get_active_users(
            "project-1"
        ) == [user1.to_dict()]

        assert manager.get_active_users(
            "project-2"
        ) == [user2.to_dict()]

        await manager.disconnect_with_presence(
            socket2,
            "project-2",
        )

        assert manager.get_active_users(
            "project-1"
        ) == [user1.to_dict()]

        assert get_events(
            socket1,
            "USER_LEFT",
        ) == []

    asyncio.run(scenario())


def test_failed_socket_presence_cleanup():

    async def scenario():
        manager = ConnectionManager()

        socket1 = create_socket()
        socket2 = create_socket()

        user1 = PresenceUser(
            id="user-1",
            name="Kshitiz Sharma",
        )

        user2 = PresenceUser(
            id="user-2",
            name="Rahul Test",
        )

        await manager.connect(
            socket1,
            "project-1",
            user=user1,
        )

        await manager.connect(
            socket2,
            "project-1",
            user=user2,
        )

        # Simulate an unexpected connection failure.
        socket2.send_json.side_effect = RuntimeError(
            "Connection lost"
        )

        await manager.broadcast_to_project(
            "project-1",
            {
                "type": "TEST_EVENT",
                "project_id": "project-1",
            },
        )

        assert manager.get_active_users(
            "project-1"
        ) == [user1.to_dict()]

        assert socket2 not in manager._connection_users
        assert socket2 not in manager._send_locks

        assert socket2 not in manager.active_connections[
            "project-1"
        ]

        left_events = get_events(
            socket1,
            "USER_LEFT",
        )

        assert len(left_events) == 1
        assert left_events[0]["user"] == user2.to_dict()

        sync_events = get_events(
            socket1,
            "PRESENCE_SYNC",
        )

        assert sync_events[-1]["users"] == [
            user1.to_dict()
        ]

        socket2.close.assert_awaited_once_with(
            code=1011
        )

    asyncio.run(scenario())