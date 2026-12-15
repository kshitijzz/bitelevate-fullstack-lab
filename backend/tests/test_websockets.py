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
