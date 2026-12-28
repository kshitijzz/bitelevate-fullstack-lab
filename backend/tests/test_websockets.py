import asyncio
import uuid
import pytest

from datetime import timedelta
from unittest.mock import AsyncMock

from starlette.websockets import WebSocketDisconnect

from app.core.security import (
    create_access_token,
    decode_access_token,
)

from app.core.websockets import (
    ConnectionManager,
    manager,
)


@pytest.fixture
def project_ids(authenticated_client):

    workspace = authenticated_client.post(
        "/api/v1/workspaces",
        json={
            "name": "WebSocket Workspace",
            "slug": f"ws-{uuid.uuid4().hex[:8]}",
        },
    )

    assert workspace.status_code == 200

    workspace_id = workspace.json()["id"]

    projects = []

    for name in ["Project A", "Project B"]:

        response = authenticated_client.post(
            "/api/v1/projects",
            json={
                "name": name,
                "client_name": "Test Client",
                "description": "WebSocket test project",
                "workspace_id": workspace_id,
            },
        )

        assert response.status_code == 200, response.text

        projects.append(response.json()["id"])

    return projects


def connect_client(client, project_id):

    return client.websocket_connect(
        f"/ws/projects/{project_id}"
    )


def assert_connected(websocket, project_id):

    assert websocket.receive_json() == {
        "type": "connection_established",
        "project_id": project_id,
    }

    event = websocket.receive_json()

    if event["type"] == "USER_JOINED":
        assert event["project_id"] == project_id
        assert "id" in event["user"]
        assert "name" in event["user"]
        event = websocket.receive_json()

    assert event["type"] == "PRESENCE_SYNC"
    assert event["project_id"] == project_id
    assert isinstance(event["users"], list)
    assert len(event["users"]) >= 1

    assert websocket.receive_json() == {
        "type": "TASK_EDIT_LOCKS_SYNC",
        "project_id": project_id,
        "locks": [],
    }


# ==========================================
# CONNECTION TESTS
# ==========================================


def test_authenticated_websocket_connection(
    authenticated_client,
    project_ids,
):

    project_id = project_ids[0]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


def test_websocket_without_token(
    authenticated_client,
    project_ids,
):

    authenticated_client.headers.pop(
        "Authorization",
        None,
    )

    with pytest.raises(WebSocketDisconnect) as exc:

        with connect_client(
            authenticated_client,
            project_ids[0],
        ):
            pytest.fail(
                "Unauthenticated connection accepted"
            )

    assert exc.value.code == 1008


def test_websocket_invalid_token(
    authenticated_client,
    project_ids,
):

    authenticated_client.headers[
        "Authorization"
    ] = "Bearer invalid-token"

    with pytest.raises(WebSocketDisconnect) as exc:

        with connect_client(
            authenticated_client,
            project_ids[0],
        ):
            pytest.fail("Invalid token accepted")

    assert exc.value.code == 1008


def test_websocket_expired_token(
    authenticated_client,
    project_ids,
):

    original_token = (
        authenticated_client.headers[
            "Authorization"
        ].split(" ", 1)[1]
    )

    payload = decode_access_token(original_token)

    expired_token = create_access_token(
        user_id=payload["sub"],
        expires_delta=timedelta(seconds=-10),
    )

    authenticated_client.headers[
        "Authorization"
    ] = f"Bearer {expired_token}"

    with pytest.raises(WebSocketDisconnect) as exc:

        with connect_client(
            authenticated_client,
            project_ids[0],
        ):
            pytest.fail("Expired token accepted")

    assert exc.value.code == 1008


def test_websocket_unknown_user(
    authenticated_client,
    project_ids,
):

    token = create_access_token(
        user_id="non-existent-user"
    )

    authenticated_client.headers[
        "Authorization"
    ] = f"Bearer {token}"

    with pytest.raises(WebSocketDisconnect) as exc:

        with connect_client(
            authenticated_client,
            project_ids[0],
        ):
            pytest.fail("Unknown user accepted")

    assert exc.value.code == 1008


def test_websocket_unauthorized_project(
    authenticated_client,
    project_ids,
):

    credentials = {
        "email": "outsider@example.com",
        "password": "Secure@123",
    }

    response = authenticated_client.post(
        "/api/v1/auth/register",
        json={
            "name": "Unauthorized User",
            **credentials,
        },
    )

    assert response.status_code == 201

    login = authenticated_client.post(
        "/api/v1/auth/login",
        json=credentials,
    )

    assert login.status_code == 200

    token = login.json()["access_token"]

    authenticated_client.headers[
        "Authorization"
    ] = f"Bearer {token}"

    with pytest.raises(WebSocketDisconnect) as exc:

        with connect_client(
            authenticated_client,
            project_ids[0],
        ):
            pytest.fail("Unauthorized user accepted")

    assert exc.value.code == 1008


def test_browser_websocket_authentication(
    authenticated_client,
    project_ids,
):

    token = authenticated_client.headers.pop(
        "Authorization"
    ).split(" ", 1)[1]

    project_id = project_ids[0]

    with authenticated_client.websocket_connect(
        f"/ws/projects/{project_id}",
        subprotocols=["bearer", token],
        headers={
            "Origin": "http://localhost:3000"
        },
    ) as websocket:

        assert websocket.accepted_subprotocol == "bearer"

        assert_connected(websocket, project_id)


def test_websocket_rejects_untrusted_origin(
    authenticated_client,
    project_ids,
):

    with pytest.raises(WebSocketDisconnect) as exc:

        with authenticated_client.websocket_connect(
            f"/ws/projects/{project_ids[0]}",
            headers={
                "Origin": "https://untrusted.example.com"
            },
        ):
            pytest.fail("Untrusted origin accepted")

    assert exc.value.code == 1008


# ==========================================
# BROADCAST TESTS
# ==========================================


def test_multiple_clients_receive_broadcast(
    authenticated_client,
    project_ids,
):

    project_id = project_ids[0]

    event = {
        "type": "task_updated",
        "task_id": "task-123",
        "status": "DONE",
    }

    with connect_client(
        authenticated_client,
        project_id,
    ) as client_one:

        assert_connected(client_one, project_id)

        with connect_client(
            authenticated_client,
            project_id,
        ) as client_two:

            assert_connected(client_two, project_id)

            # The existing connection receives a presence sync.
            presence = client_one.receive_json()
            assert presence["type"] == "PRESENCE_SYNC"
            assert presence["project_id"] == project_id
            assert len(presence["users"]) == 1

            assert client_one.receive_json() == {
                "type": "TASK_EDIT_LOCKS_SYNC",
                "project_id": project_id,
                "locks": [],
            }

            authenticated_client.portal.call(
                manager.broadcast_to_project,
                project_id,
                event,
            )

            assert client_one.receive_json() == event
            assert client_two.receive_json() == event


def test_websocket_project_room_isolation(
    authenticated_client,
    project_ids,
):

    project_a, project_b = project_ids

    event_a = {
        "type": "task_updated",
        "project_id": project_a,
    }

    event_b = {
        "type": "task_created",
        "project_id": project_b,
    }

    with connect_client(
        authenticated_client,
        project_a,
    ) as client_a:

        assert_connected(client_a, project_a)

        with connect_client(
            authenticated_client,
            project_b,
        ) as client_b:

            assert_connected(client_b, project_b)

            authenticated_client.portal.call(
                manager.broadcast_to_project,
                project_a,
                event_a,
            )

            authenticated_client.portal.call(
                manager.broadcast_to_project,
                project_b,
                event_b,
            )

            assert client_a.receive_json() == event_a
            assert client_b.receive_json() == event_b

            # Confirm no additional leaked events.
            client_a.send_text("ping")
            client_b.send_text("ping")

            assert client_a.receive_json() == {
                "type": "pong"
            }

            assert client_b.receive_json() == {
                "type": "pong"
            }


def test_websocket_disconnect_cleanup(
    authenticated_client,
    project_ids,
):

    project_id = project_ids[0]

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        assert len(
            manager.active_connections[project_id]
        ) == 1

    assert project_id not in manager.active_connections


# ==========================================
# CONNECTION MANAGER UNIT TESTS
# ==========================================


def test_broadcast_to_empty_room():

    connection_manager = ConnectionManager()

    asyncio.run(
        connection_manager.broadcast_to_project(
            "empty-project",
            {"type": "test_event"},
        )
    )

    assert connection_manager.active_connections == {}


def test_broadcast_handles_failed_connection():

    async def scenario():

        connection_manager = ConnectionManager()

        healthy_socket = AsyncMock()
        failed_socket = AsyncMock()

        failed_socket.send_json.side_effect = (
            RuntimeError("Connection lost")
        )

        project_id = "test-project"

        await connection_manager.connect(
            healthy_socket,
            project_id,
        )

        await connection_manager.connect(
            failed_socket,
            project_id,
        )

        event = {"type": "task_updated"}

        await connection_manager.broadcast_to_project(
            project_id,
            event,
        )

        healthy_socket.send_json.assert_awaited_once_with(
            event
        )

        assert failed_socket not in (
            connection_manager.active_connections[
                project_id
            ]
        )

        assert healthy_socket in (
            connection_manager.active_connections[
                project_id
            ]
        )

    asyncio.run(scenario())


def test_broadcast_sends_concurrently():

    async def scenario():

        connection_manager = ConnectionManager()

        first_socket = AsyncMock()
        second_socket = AsyncMock()

        first_started = asyncio.Event()
        second_started = asyncio.Event()

        async def first_send(event):
            first_started.set()
            await second_started.wait()

        async def second_send(event):
            second_started.set()
            await first_started.wait()

        first_socket.send_json.side_effect = first_send
        second_socket.send_json.side_effect = second_send

        project_id = "concurrent-project"

        await connection_manager.connect(
            first_socket,
            project_id,
        )

        await connection_manager.connect(
            second_socket,
            project_id,
        )

        await asyncio.wait_for(
            connection_manager.broadcast_to_project(
                project_id,
                {"type": "test_event"},
            ),
            timeout=2,
        )

        first_socket.send_json.assert_awaited_once()
        second_socket.send_json.assert_awaited_once()

    asyncio.run(scenario())


# ==========================================
# COOKIE AUTHENTICATION REGRESSION TESTS
# ==========================================


def test_websocket_cookie_authentication(
    authenticated_client,
    project_ids,
    monkeypatch,
):
    monkeypatch.setenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000",
    )

    token = authenticated_client.headers.pop(
        "Authorization"
    ).split(" ", 1)[1]

    authenticated_client.cookies.clear()

    authenticated_client.cookies.set(
        "access_token",
        token,
    )

    project_id = project_ids[0]

    with authenticated_client.websocket_connect(
        f"/ws/projects/{project_id}",
        headers={
            "Origin": "http://localhost:3000"
        },
    ) as websocket:

        assert websocket.accepted_subprotocol is None

        assert_connected(websocket, project_id)

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


def test_websocket_cookie_rejects_untrusted_origin(
    authenticated_client,
    project_ids,
    monkeypatch,
):
    monkeypatch.setenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000",
    )

    token = authenticated_client.headers.pop(
        "Authorization"
    ).split(" ", 1)[1]

    authenticated_client.cookies.clear()

    authenticated_client.cookies.set(
        "access_token",
        token,
    )

    with pytest.raises(WebSocketDisconnect) as exc:

        with authenticated_client.websocket_connect(
            f"/ws/projects/{project_ids[0]}",
            headers={
                "Origin": "https://untrusted.example.com"
            },
        ):
            pytest.fail(
                "Cookie authentication accepted an untrusted origin"
            )

    assert exc.value.code == 1008


def test_websocket_cookie_requires_origin(
    authenticated_client,
    project_ids,
):
    token = authenticated_client.headers.pop(
        "Authorization"
    ).split(" ", 1)[1]

    authenticated_client.headers.pop(
        "Origin",
        None,
    )

    authenticated_client.cookies.clear()

    authenticated_client.cookies.set(
        "access_token",
        token,
    )

    with pytest.raises(WebSocketDisconnect) as exc:

        with authenticated_client.websocket_connect(
            f"/ws/projects/{project_ids[0]}"
        ):
            pytest.fail(
                "Cookie authentication accepted without an origin"
            )

    assert exc.value.code == 1008


def test_websocket_rejects_invalid_access_cookie(
    authenticated_client,
    project_ids,
    monkeypatch,
):
    monkeypatch.setenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000",
    )

    authenticated_client.headers.pop(
        "Authorization",
        None,
    )

    authenticated_client.cookies.clear()

    authenticated_client.cookies.set(
        "access_token",
        "invalid-token",
    )

    with pytest.raises(WebSocketDisconnect) as exc:

        with authenticated_client.websocket_connect(
            f"/ws/projects/{project_ids[0]}",
            headers={
                "Origin": "http://localhost:3000"
            },
        ):
            pytest.fail(
                "Invalid access token cookie accepted"
            )

    assert exc.value.code == 1008


def test_websocket_rejects_expired_access_cookie(
    authenticated_client,
    project_ids,
    monkeypatch,
):
    monkeypatch.setenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000",
    )

    original_token = authenticated_client.headers.pop(
        "Authorization"
    ).split(" ", 1)[1]

    payload = decode_access_token(original_token)

    assert payload is not None

    expired_token = create_access_token(
        user_id=payload["sub"],
        expires_delta=timedelta(seconds=-10),
    )

    authenticated_client.cookies.clear()

    authenticated_client.cookies.set(
        "access_token",
        expired_token,
    )

    with pytest.raises(WebSocketDisconnect) as exc:

        with authenticated_client.websocket_connect(
            f"/ws/projects/{project_ids[0]}",
            headers={
                "Origin": "http://localhost:3000"
            },
        ):
            pytest.fail(
                "Expired access token cookie accepted"
            )

    assert exc.value.code == 1008


def test_websocket_authorization_header_takes_precedence(
    authenticated_client,
    project_ids,
    monkeypatch,
):
    monkeypatch.setenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000",
    )

    # Keep the existing valid Authorization header.
    assert authenticated_client.headers.get(
        "Authorization"
    )

    authenticated_client.cookies.clear()

    authenticated_client.cookies.set(
        "access_token",
        "invalid-token",
    )

    project_id = project_ids[0]

    with authenticated_client.websocket_connect(
        f"/ws/projects/{project_id}",
        headers={
            "Origin": "http://localhost:3000"
        },
    ) as websocket:

        assert_connected(websocket, project_id)

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


# ==========================================
# REAL-TIME TASK MOVEMENT TESTS
# ==========================================


def create_movement_test_task(client, project_id):
    response = client.post(
        "/api/v1/tasks",
        json={
            "title": "Collaborative task",
            "project_id": project_id,
            "status": "TODO",
            "priority": "MEDIUM",
        },
    )

    assert response.status_code == 200, response.text

    return response.json()


def test_task_movement_broadcast_to_multiple_clients(
    authenticated_client,
    project_ids,
):
    project_id = project_ids[0]

    task = create_movement_test_task(
        authenticated_client,
        project_id,
    )

    task_id = task["id"]

    with connect_client(
        authenticated_client,
        project_id,
    ) as client_one:

        assert_connected(client_one, project_id)

        with connect_client(
            authenticated_client,
            project_id,
        ) as client_two:

            assert_connected(client_two, project_id)

            # The existing connection receives a presence sync.
            presence = client_one.receive_json()
            assert presence["type"] == "PRESENCE_SYNC"
            assert presence["project_id"] == project_id
            assert len(presence["users"]) == 1

            assert client_one.receive_json() == {
                "type": "TASK_EDIT_LOCKS_SYNC",
                "project_id": project_id,
                "locks": [],
            }

            response = authenticated_client.patch(
                f"/api/v1/tasks/{task_id}",
                json={"status": "IN_PROGRESS"},
            )

            assert response.status_code == 200, response.text

            updated_task = response.json()

            assert updated_task["status"] == "IN_PROGRESS"

            token = authenticated_client.headers[
                "Authorization"
            ].split(" ", 1)[1]

            payload = decode_access_token(token)

            assert payload is not None

            expected_event = {
                "type": "TASK_MOVED",
                "project_id": project_id,
                "task_id": task_id,
                "old_status": "TODO",
                "new_status": "IN_PROGRESS",
                "updated_at": updated_task["updated_at"],
                "actor_id": payload["sub"],
            }

            client_one.send_text("ping")
            client_two.send_text("ping")

            assert client_one.receive_json() == expected_event
            assert client_two.receive_json() == expected_event

            assert client_one.receive_json() == {
                "type": "pong"
            }

            assert client_two.receive_json() == {
                "type": "pong"
            }


def test_task_movement_project_isolation(
    authenticated_client,
    project_ids,
):
    project_a, project_b = project_ids

    task = create_movement_test_task(
        authenticated_client,
        project_a,
    )

    task_id = task["id"]

    with connect_client(
        authenticated_client,
        project_a,
    ) as client_a:

        assert_connected(client_a, project_a)

        with connect_client(
            authenticated_client,
            project_b,
        ) as client_b:

            assert_connected(client_b, project_b)

            response = authenticated_client.patch(
                f"/api/v1/tasks/{task_id}",
                json={"status": "DONE"},
            )

            assert response.status_code == 200, response.text

            client_a.send_text("ping")
            client_b.send_text("ping")

            event = client_a.receive_json()

            assert event["type"] == "TASK_MOVED"
            assert event["project_id"] == project_a
            assert event["task_id"] == task_id
            assert event["old_status"] == "TODO"
            assert event["new_status"] == "DONE"

            assert client_a.receive_json() == {
                "type": "pong"
            }

            # Project B must not receive the movement.
            assert client_b.receive_json() == {
                "type": "pong"
            }


def test_unchanged_task_status_does_not_broadcast(
    authenticated_client,
    project_ids,
):
    project_id = project_ids[0]

    task = create_movement_test_task(
        authenticated_client,
        project_id,
    )

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        response = authenticated_client.patch(
            f"/api/v1/tasks/{task['id']}",
            json={"status": "TODO"},
        )

        assert response.status_code == 200, response.text

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


def test_priority_update_does_not_broadcast_task_moved(
    authenticated_client,
    project_ids,
):
    project_id = project_ids[0]

    task = create_movement_test_task(
        authenticated_client,
        project_id,
    )

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        response = authenticated_client.patch(
            f"/api/v1/tasks/{task['id']}",
            json={"priority": "HIGH"},
        )

        assert response.status_code == 200, response.text

        assert response.json()["priority"] == "HIGH"

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }


def test_unauthorized_task_movement_does_not_broadcast(
    authenticated_client,
    project_ids,
):
    project_id = project_ids[0]

    task = create_movement_test_task(
        authenticated_client,
        project_id,
    )

    original_authorization = authenticated_client.headers[
        "Authorization"
    ]

    credentials = {
        "email": f"outsider-{uuid.uuid4().hex[:8]}@example.com",
        "password": "Secure@123",
    }

    registration = authenticated_client.post(
        "/api/v1/auth/register",
        json={
            "name": "Unauthorized User",
            **credentials,
        },
    )

    assert registration.status_code == 201

    login = authenticated_client.post(
        "/api/v1/auth/login",
        json=credentials,
    )

    assert login.status_code == 200

    outsider_token = login.json()["access_token"]

    authenticated_client.headers[
        "Authorization"
    ] = original_authorization

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        try:
            authenticated_client.headers[
                "Authorization"
            ] = f"Bearer {outsider_token}"

            response = authenticated_client.patch(
                f"/api/v1/tasks/{task['id']}",
                json={"status": "DONE"},
            )

            assert response.status_code == 403

            websocket.send_text("ping")

            assert websocket.receive_json() == {
                "type": "pong"
            }

        finally:
            authenticated_client.headers[
                "Authorization"
            ] = original_authorization


def test_failed_task_commit_does_not_broadcast(
    authenticated_client,
    project_ids,
    monkeypatch,
):
    from sqlalchemy.orm import Session

    project_id = project_ids[0]

    task = create_movement_test_task(
        authenticated_client,
        project_id,
    )

    def fail_commit(self):
        raise RuntimeError("Simulated database commit failure")

    with connect_client(
        authenticated_client,
        project_id,
    ) as websocket:

        assert_connected(websocket, project_id)

        with monkeypatch.context() as patch:
            patch.setattr(
                Session,
                "commit",
                fail_commit,
            )

            with pytest.raises(
                RuntimeError,
                match="Simulated database commit failure",
            ):
                authenticated_client.patch(
                    f"/api/v1/tasks/{task['id']}",
                    json={"status": "DONE"},
                )

        websocket.send_text("ping")

        assert websocket.receive_json() == {
            "type": "pong"
        }

        # Verify the failed update was rolled back.
        response = authenticated_client.get(
            f"/api/v1/projects/{project_id}/tasks"
        )

        assert response.status_code == 200

        persisted_task = next(
            item
            for item in response.json()["items"]
            if item["id"] == task["id"]
        )

        assert persisted_task["status"] == "TODO"