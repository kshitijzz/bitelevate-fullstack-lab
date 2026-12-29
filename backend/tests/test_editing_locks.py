import asyncio
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest

from app.models import ProjectMember, ProjectRole
from app.core.security import decode_access_token

from app.core.websockets import (
    ConnectionManager,
    PresenceUser,
    manager,
)


@pytest.fixture
def editing_task(authenticated_client):
    client = authenticated_client

    workspace = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Editing Lock Workspace",
            "slug": f"editing-{uuid4().hex}",
        },
    )

    assert workspace.status_code == 200

    project = client.post(
        "/api/v1/projects",
        json={
            "name": "Editing Lock Project",
            "client_name": "Test Client",
            "workspace_id": workspace.json()["id"],
        },
    )

    assert project.status_code == 200

    project_id = project.json()["id"]

    task = client.post(
        "/api/v1/tasks",
        json={
            "title": "Collaborative editing task",
            "description": "Original description",
            "project_id": project_id,
            "status": "TODO",
        },
    )

    assert task.status_code == 200

    return {
        "project_id": project_id,
        "task_id": task.json()["id"],
    }


def get_events(socket, event_type):
    return [
        call.args[0]
        for call in socket.send_json.call_args_list
        if call.args[0]["type"] == event_type
    ]


def connect_client(client, project_id):
    return client.websocket_connect(
        f"/ws/projects/{project_id}"
    )


def assert_connected(
    websocket,
    project_id,
    expected_locks=None,
):
    assert websocket.receive_json() == {
        "type": "connection_established",
        "project_id": project_id,
    }

    event = websocket.receive_json()

    if event["type"] == "USER_JOINED":
        event = websocket.receive_json()

    assert event["type"] == "PRESENCE_SYNC"
    assert event["project_id"] == project_id

    assert websocket.receive_json() == {
        "type": "TASK_EDIT_LOCKS_SYNC",
        "project_id": project_id,
        "locks": (
            expected_locks
            if expected_locks is not None
            else []
        ),
    }


# ==========================================
# CONNECTION MANAGER TESTS
# ==========================================


def test_editing_lock_broadcast():

    async def scenario():
        connection_manager = ConnectionManager()

        editor = AsyncMock()
        teammate = AsyncMock()

        user = PresenceUser(
            id="user-1",
            name="Alex",
        )

        await connection_manager.connect(
            editor,
            "project-1",
            user=user,
        )

        await connection_manager.connect(
            teammate,
            "project-1",
            user=PresenceUser("user-2", "Sam"),
        )

        await connection_manager.start_editing(
            editor,
            "project-1",
            "task-1",
        )

        expected_event = {
            "type": "TASK_EDIT_LOCKED",
            "project_id": "project-1",
            "task_id": "task-1",
            "user": user.to_dict(),
        }

        assert get_events(
            teammate,
            "TASK_EDIT_LOCKED",
        ) == [expected_event]

        assert connection_manager.get_editing_locks(
            "project-1"
        ) == [
            {
                "task_id": "task-1",
                "user": user.to_dict(),
            }
        ]

    asyncio.run(scenario())


def test_editing_unlock_broadcast():

    async def scenario():
        connection_manager = ConnectionManager()

        editor = AsyncMock()
        teammate = AsyncMock()

        user = PresenceUser("user-1", "Alex")

        await connection_manager.connect(
            editor,
            "project-1",
            user=user,
        )

        await connection_manager.connect(
            teammate,
            "project-1",
            user=PresenceUser("user-2", "Sam"),
        )

        await connection_manager.start_editing(
            editor,
            "project-1",
            "task-1",
        )

        await connection_manager.stop_editing(
            editor,
            "project-1",
            "task-1",
        )

        assert get_events(
            teammate,
            "TASK_EDIT_UNLOCKED",
        ) == [
            {
                "type": "TASK_EDIT_UNLOCKED",
                "project_id": "project-1",
                "task_id": "task-1",
                "user": user.to_dict(),
            }
        ]

        assert connection_manager.get_editing_locks(
            "project-1"
        ) == []

    asyncio.run(scenario())


def test_duplicate_editing_event_is_ignored():

    async def scenario():
        connection_manager = ConnectionManager()
        socket = AsyncMock()

        await connection_manager.connect(
            socket,
            "project-1",
            user=PresenceUser("user-1", "Alex"),
        )

        for _ in range(2):
            await connection_manager.start_editing(
                socket,
                "project-1",
                "task-1",
            )

        assert len(
            get_events(socket, "TASK_EDIT_LOCKED")
        ) == 1

        assert len(
            connection_manager.get_editing_locks(
                "project-1"
            )
        ) == 1

    asyncio.run(scenario())


def test_multiple_tabs_preserve_editing_lock():

    async def scenario():
        connection_manager = ConnectionManager()

        first_tab = AsyncMock()
        second_tab = AsyncMock()
        teammate = AsyncMock()

        user = PresenceUser("user-1", "Alex")

        await connection_manager.connect(
            first_tab,
            "project-1",
            user=user,
        )

        await connection_manager.connect(
            second_tab,
            "project-1",
            user=user,
        )

        await connection_manager.connect(
            teammate,
            "project-1",
            user=PresenceUser("user-2", "Sam"),
        )

        await connection_manager.start_editing(
            first_tab,
            "project-1",
            "task-1",
        )

        await connection_manager.start_editing(
            second_tab,
            "project-1",
            "task-1",
        )

        assert len(
            connection_manager.get_editing_locks(
                "project-1"
            )
        ) == 1

        await connection_manager.disconnect_with_presence(
            first_tab,
            "project-1",
        )

        assert len(
            connection_manager.get_editing_locks(
                "project-1"
            )
        ) == 1

        assert get_events(
            teammate,
            "TASK_EDIT_UNLOCKED",
        ) == []

        await connection_manager.disconnect_with_presence(
            second_tab,
            "project-1",
        )

        assert connection_manager.get_editing_locks(
            "project-1"
        ) == []

        assert len(
            get_events(
                teammate,
                "TASK_EDIT_UNLOCKED",
            )
        ) == 1

    asyncio.run(scenario())


def test_multiple_users_can_edit_same_task():

    async def scenario():
        connection_manager = ConnectionManager()

        first_editor = AsyncMock()
        second_editor = AsyncMock()

        await connection_manager.connect(
            first_editor,
            "project-1",
            user=PresenceUser("user-1", "Alex"),
        )

        await connection_manager.connect(
            second_editor,
            "project-1",
            user=PresenceUser("user-2", "Sam"),
        )

        await connection_manager.start_editing(
            first_editor,
            "project-1",
            "task-1",
        )

        await connection_manager.start_editing(
            second_editor,
            "project-1",
            "task-1",
        )

        locks = connection_manager.get_editing_locks(
            "project-1"
        )

        assert len(locks) == 2

        assert {
            lock["user"]["id"]
            for lock in locks
        } == {"user-1", "user-2"}

        await connection_manager.stop_editing(
            first_editor,
            "project-1",
            "task-1",
        )

        locks = connection_manager.get_editing_locks(
            "project-1"
        )

        assert len(locks) == 1
        assert locks[0]["user"]["id"] == "user-2"

    asyncio.run(scenario())


def test_editing_locks_are_project_isolated():

    async def scenario():
        connection_manager = ConnectionManager()

        editor = AsyncMock()
        outsider = AsyncMock()

        await connection_manager.connect(
            editor,
            "project-1",
            user=PresenceUser("user-1", "Alex"),
        )

        await connection_manager.connect(
            outsider,
            "project-2",
            user=PresenceUser("user-2", "Sam"),
        )

        await connection_manager.start_editing(
            editor,
            "project-1",
            "task-1",
        )

        assert get_events(
            outsider,
            "TASK_EDIT_LOCKED",
        ) == []

        assert connection_manager.get_editing_locks(
            "project-2"
        ) == []

    asyncio.run(scenario())


def test_new_connection_receives_existing_locks():

    async def scenario():
        connection_manager = ConnectionManager()

        editor = AsyncMock()
        newcomer = AsyncMock()

        user = PresenceUser("user-1", "Alex")

        await connection_manager.connect(
            editor,
            "project-1",
            user=user,
        )

        await connection_manager.start_editing(
            editor,
            "project-1",
            "task-1",
        )

        await connection_manager.connect(
            newcomer,
            "project-1",
            user=PresenceUser("user-2", "Sam"),
        )

        events = get_events(
            newcomer,
            "TASK_EDIT_LOCKS_SYNC",
        )

        assert events[-1] == {
            "type": "TASK_EDIT_LOCKS_SYNC",
            "project_id": "project-1",
            "locks": [
                {
                    "task_id": "task-1",
                    "user": user.to_dict(),
                }
            ],
        }

    asyncio.run(scenario())


def test_failed_socket_releases_editing_lock():

    async def scenario():
        connection_manager = ConnectionManager()

        editor = AsyncMock()
        teammate = AsyncMock()

        await connection_manager.connect(
            editor,
            "project-1",
            user=PresenceUser("user-1", "Alex"),
        )

        await connection_manager.connect(
            teammate,
            "project-1",
            user=PresenceUser("user-2", "Sam"),
        )

        await connection_manager.start_editing(
            editor,
            "project-1",
            "task-1",
        )

        editor.send_json.side_effect = RuntimeError(
            "Connection lost"
        )

        await connection_manager.broadcast_to_project(
            "project-1",
            {"type": "test_event"},
        )

        assert connection_manager.get_editing_locks(
            "project-1"
        ) == []

        assert len(
            get_events(
                teammate,
                "TASK_EDIT_UNLOCKED",
            )
        ) == 1

        editor.close.assert_awaited_once_with(
            code=1011
        )

    asyncio.run(scenario())


# ==========================================
# WEBSOCKET ENDPOINT INTEGRATION TESTS
# ==========================================


def test_websocket_start_and_stop_editing(
    authenticated_client,
    editing_task,
):
    project_id = editing_task["project_id"]
    task_id = editing_task["task_id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": task_id,
        })

        locked = websocket.receive_json()

        assert locked["type"] == "TASK_EDIT_LOCKED"
        assert locked["task_id"] == task_id
        assert locked["project_id"] == project_id

        assert websocket.receive_json() == {
            "type": "TASK_EDIT_LOCKS_SYNC",
            "project_id": project_id,
            "locks": [
                {
                    "task_id": task_id,
                    "user": locked["user"],
                }
            ],
        }

        websocket.send_json({
            "type": "USER_STOPPED_EDITING_TASK",
            "task_id": task_id,
        })

        assert websocket.receive_json() == {
            "type": "TASK_EDIT_UNLOCKED",
            "project_id": project_id,
            "task_id": task_id,
            "user": locked["user"],
        }

        assert websocket.receive_json() == {
            "type": "TASK_EDIT_LOCKS_SYNC",
            "project_id": project_id,
            "locks": [],
        }


def test_websocket_disconnect_releases_lock(
    authenticated_client,
    editing_task,
):
    project_id = editing_task["project_id"]
    task_id = editing_task["task_id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": task_id,
        })

        assert websocket.receive_json()[
            "type"
        ] == "TASK_EDIT_LOCKED"

        assert websocket.receive_json()[
            "type"
        ] == "TASK_EDIT_LOCKS_SYNC"

        assert len(
            manager.get_editing_locks(project_id)
        ) == 1

    assert manager.get_editing_locks(
        project_id
    ) == []


def test_websocket_rejects_nonexistent_task(
    authenticated_client,
    editing_task,
):
    project_id = editing_task["project_id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": str(uuid4()),
        })

        event = websocket.receive_json()

        assert event["type"] == "TASK_EDIT_ERROR"
        assert event["code"] == "TASK_NOT_FOUND"

        assert manager.get_editing_locks(
            project_id
        ) == []

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


def test_websocket_rejects_deleted_task(
    authenticated_client,
    editing_task,
):
    project_id = editing_task["project_id"]
    task_id = editing_task["task_id"]

    response = authenticated_client.delete(
        f"/api/v1/tasks/{task_id}"
    )

    assert response.status_code in (200, 204)

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": task_id,
        })

        event = websocket.receive_json()

        assert event["type"] == "TASK_EDIT_ERROR"
        assert event["code"] == "TASK_NOT_FOUND"

        assert manager.get_editing_locks(
            project_id
        ) == []


def test_websocket_rejects_task_from_another_project(
    authenticated_client,
    editing_task,
):
    client = authenticated_client

    workspace = client.post(
        "/api/v1/workspaces",
        json={
            "name": "Another Workspace",
            "slug": f"another-{uuid4().hex}",
        },
    )

    assert workspace.status_code == 200

    project = client.post(
        "/api/v1/projects",
        json={
            "name": "Another Project",
            "client_name": "Test Client",
            "workspace_id": workspace.json()["id"],
        },
    )

    assert project.status_code == 200

    other_project_id = project.json()["id"]

    with connect_client(
        client,
        other_project_id,
    ) as websocket:

        assert_connected(
            websocket,
            other_project_id,
        )

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": editing_task["task_id"],
        })

        event = websocket.receive_json()

        assert event["type"] == "TASK_EDIT_ERROR"
        assert event["code"] == "TASK_NOT_FOUND"

        assert manager.get_editing_locks(
            other_project_id
        ) == []


@pytest.mark.parametrize(
    "message,expected_code",
    [
        ("invalid-json", "INVALID_JSON"),
        ("[]", "INVALID_MESSAGE"),
        ('{"type":"UNKNOWN"}', "UNSUPPORTED_EVENT"),
        ('{"type":"USER_EDITING_TASK"}', "INVALID_TASK_ID"),
        (
            '{"type":"USER_EDITING_TASK","task_id":123}',
            "INVALID_TASK_ID",
        ),
        (
            '{"type":"USER_EDITING_TASK","task_id":""}',
            "INVALID_TASK_ID",
        ),
        ("x" * 4097, "MESSAGE_TOO_LARGE"),
    ],
)
def test_websocket_rejects_malformed_messages(
    authenticated_client,
    editing_task,
    message,
    expected_code,
):
    project_id = editing_task["project_id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_text(message)

        event = websocket.receive_json()

        assert event["type"] == "TASK_EDIT_ERROR"
        assert event["code"] == expected_code

        # Invalid messages must not terminate
        # the WebSocket connection.
        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


def test_websocket_rejects_project_mismatch(
    authenticated_client,
    editing_task,
):
    project_id = editing_task["project_id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": editing_task["task_id"],
            "project_id": "different-project",
        })

        event = websocket.receive_json()

        assert event["type"] == "TASK_EDIT_ERROR"
        assert event["code"] == "PROJECT_MISMATCH"

        assert manager.get_editing_locks(
            project_id
        ) == []


def test_websocket_ignores_spoofed_user_identity(
    authenticated_client,
    editing_task,
):
    project_id = editing_task["project_id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_json({
            "type": "USER_EDITING_TASK",
            "task_id": editing_task["task_id"],
            "user": {
                "id": "fake-user",
                "name": "Fake User",
            },
        })

        event = websocket.receive_json()

        assert event["type"] == "TASK_EDIT_LOCKED"
        assert event["user"]["id"] != "fake-user"
        assert event["user"]["name"] != "Fake User"

        assert websocket.receive_json()[
            "type"
        ] == "TASK_EDIT_LOCKS_SYNC"

def test_viewer_cannot_acquire_editing_lock(
    authenticated_client,
    editing_task,
    regression_db,
):
    client = authenticated_client

    project_id = editing_task["project_id"]
    task_id = editing_task["task_id"]

    admin_authorization = client.headers[
        "Authorization"
    ]

    # Create a separate viewer account.
    credentials = {
        "email": f"viewer-{uuid4().hex}@example.com",
        "password": "Secure@123",
    }

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Project Viewer",
            **credentials,
        },
    )

    assert registration.status_code == 201

    viewer_id = registration.json()["id"]

    login = client.post(
        "/api/v1/auth/login",
        json=credentials,
    )

    assert login.status_code == 200

    viewer_token = login.json()["access_token"]

    # Assign VIEWER membership in the isolated test database.
    db = regression_db()

    try:
        membership = ProjectMember(
            project_id=project_id,
            user_id=viewer_id,
            role=ProjectRole.VIEWER.value,
        )

        db.add(membership)
        db.commit()

    finally:
        db.close()

    client.headers[
        "Authorization"
    ] = admin_authorization

    admin_token = admin_authorization.split(" ", 1)[1]
    admin_payload = decode_access_token(admin_token)

    assert admin_payload is not None

    with client.websocket_connect(
        f"/ws/projects/{project_id}",
        headers={
            "Authorization": admin_authorization,
        },
    ) as admin_socket:

        assert_connected(
            admin_socket,
            project_id,
        )

        with client.websocket_connect(
            f"/ws/projects/{project_id}",
            headers={
                "Authorization": f"Bearer {viewer_token}",
            },
        ) as viewer_socket:

            # VIEWER can connect because it has read access.
            assert_connected(
                viewer_socket,
                project_id,
            )

            # Consume presence updates on the admin socket.
            joined = admin_socket.receive_json()

            assert joined["type"] == "USER_JOINED"
            assert joined["user"]["id"] == viewer_id

            presence = admin_socket.receive_json()

            assert presence["type"] == "PRESENCE_SYNC"
            assert len(presence["users"]) == 2

            assert admin_socket.receive_json() == {
                "type": "TASK_EDIT_LOCKS_SYNC",
                "project_id": project_id,
                "locks": [],
            }

            # VIEWER attempts to acquire an editing lock.
            viewer_socket.send_json({
                "type": "USER_EDITING_TASK",
                "task_id": task_id,
            })

            error = viewer_socket.receive_json()

            assert error["type"] == "TASK_EDIT_ERROR"
            assert error["code"] == "EDIT_PERMISSION_DENIED"

            # No unauthorized editing lock was created.
            assert manager.get_editing_locks(
                project_id
            ) == []

            # Confirm no unauthorized event was broadcast.
            admin_socket.send_text("ping")

            assert admin_socket.receive_json() == {
                "type": "pong",
            }

            # ADMIN starts editing the task.
            admin_socket.send_json({
                "type": "USER_EDITING_TASK",
                "task_id": task_id,
            })

            admin_event = admin_socket.receive_json()

            assert admin_event["type"] == "TASK_EDIT_LOCKED"
            assert admin_event["task_id"] == task_id
            assert admin_event["user"]["id"] == admin_payload["sub"]

            # VIEWER must receive the editing warning.
            viewer_event = viewer_socket.receive_json()

            assert viewer_event == admin_event

            expected_sync = {
                "type": "TASK_EDIT_LOCKS_SYNC",
                "project_id": project_id,
                "locks": [
                    {
                        "task_id": task_id,
                        "user": admin_event["user"],
                    }
                ],
            }

            assert admin_socket.receive_json() == expected_sync
            assert viewer_socket.receive_json() == expected_sync

            # VIEWER cannot release another user's lock.
            viewer_socket.send_json({
                "type": "USER_STOPPED_EDITING_TASK",
                "task_id": task_id,
            })

            viewer_socket.send_text("ping")

            assert viewer_socket.receive_json() == {
                "type": "pong",
            }

            assert len(
                manager.get_editing_locks(project_id)
            ) == 1

            # ADMIN releases the editing lock.
            admin_socket.send_json({
                "type": "USER_STOPPED_EDITING_TASK",
                "task_id": task_id,
            })

            expected_unlock = {
                "type": "TASK_EDIT_UNLOCKED",
                "project_id": project_id,
                "task_id": task_id,
                "user": admin_event["user"],
            }

            assert admin_socket.receive_json() == expected_unlock
            assert viewer_socket.receive_json() == expected_unlock

            empty_sync = {
                "type": "TASK_EDIT_LOCKS_SYNC",
                "project_id": project_id,
                "locks": [],
            }

            assert admin_socket.receive_json() == empty_sync
            assert viewer_socket.receive_json() == empty_sync

            assert manager.get_editing_locks(
                project_id
            ) == []