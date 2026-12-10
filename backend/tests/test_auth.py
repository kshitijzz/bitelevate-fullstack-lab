import pytest

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.database import get_db
from app.models import Base, User
from app.models.refresh_token import RefreshToken

from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    ACCESS_TOKEN_EXPIRE_MINUTES,
)


REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
REFRESH_URL = "/api/v1/auth/refresh"


TEST_USER = {
    "name": "Test Developer",
    "email": "developer@example.com",
    "password": "Secure@123",
}


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv(
        "JWT_SECRET_KEY",
        "test-only-secret-key-for-authentication-123456789",
    )


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite://",
        connect_args={
            "check_same_thread": False
        },
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )

    Base.metadata.create_all(bind=engine)

    try:
        yield TestingSessionLocal
    finally:
        engine.dispose()


@pytest.fixture
def client(test_db):
    def override_get_db():
        db = test_db()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[
        get_db
    ] = override_get_db

    try:
        # HTTPS is necessary for Secure cookies.
        with TestClient(
            app,
            base_url="https://testserver",
        ) as test_client:
            yield test_client

    finally:
        app.dependency_overrides.pop(
            get_db,
            None,
        )


@pytest.fixture
def registered_user(client):
    response = client.post(
        REGISTER_URL,
        json=TEST_USER,
    )

    assert response.status_code == 201

    return response.json()


def login(client):
    return client.post(
        LOGIN_URL,
        json={
            "email": TEST_USER["email"],
            "password": TEST_USER["password"],
        },
    )


# ==========================================
# REGISTRATION TESTS
# ==========================================


def test_register_success(client):
    response = client.post(
        REGISTER_URL,
        json=TEST_USER,
    )

    assert response.status_code == 201

    data = response.json()

    assert data["name"] == "Test Developer"
    assert data["email"] == "developer@example.com"
    assert "id" in data
    assert "created_at" in data

    assert "password" not in data
    assert "hashed_password" not in data
    assert "Secure@123" not in response.text


def test_register_password_is_hashed(
    client,
    test_db,
):
    password = TEST_USER["password"]

    response = client.post(
        REGISTER_URL,
        json=TEST_USER,
    )

    assert response.status_code == 201

    with test_db() as db:
        user = (
            db.query(User)
            .filter(
                User.email == TEST_USER["email"]
            )
            .first()
        )

        assert user is not None
        assert user.hashed_password is not None
        assert user.hashed_password != password

        assert user.hashed_password.startswith("$2b$")
        assert len(user.hashed_password) == 60

        assert verify_password(
            password,
            user.hashed_password,
        ) is True

        assert verify_password(
            "Wrong@123",
            user.hashed_password,
        ) is False

        assert user.hashed_password not in response.text


def test_register_password_hash_uses_unique_salt():
    password = TEST_USER["password"]

    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != password
    assert second_hash != password
    assert first_hash != second_hash

    assert verify_password(
        password,
        first_hash,
    ) is True

    assert verify_password(
        password,
        second_hash,
    ) is True

    assert verify_password(
        "Wrong@123",
        first_hash,
    ) is False


def test_register_duplicate_email(client):
    first_response = client.post(
        REGISTER_URL,
        json=TEST_USER,
    )

    second_response = client.post(
        REGISTER_URL,
        json=TEST_USER,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409

    assert (
        second_response.json()["detail"]
        == "Email is already registered"
    )


def test_register_case_insensitive_email(client):
    first_response = client.post(
        REGISTER_URL,
        json=TEST_USER,
    )

    second_response = client.post(
        REGISTER_URL,
        json={
            "name": "Second Developer",
            "email": "DEVELOPER@EXAMPLE.COM",
            "password": "Secure@456",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


@pytest.mark.parametrize(
    "password",
    [
        "abc123",
        "password123",
        "password@",
        "password123 ",
        "A" * 72 + "@1",
        "é" * 36 + "@1",
        "Secure@123\x00",
    ],
)
def test_register_weak_password(
    client,
    test_db,
    password,
):
    response = client.post(
        REGISTER_URL,
        json={
            **TEST_USER,
            "password": password,
        },
    )

    assert response.status_code == 422

    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error
        assert password not in error["msg"]

    with test_db() as db:
        assert db.query(User).count() == 0


def test_register_invalid_email(client):
    response = client.post(
        REGISTER_URL,
        json={
            **TEST_USER,
            "email": "invalid-email",
        },
    )

    assert response.status_code == 422


def test_register_empty_name(client):
    response = client.post(
        REGISTER_URL,
        json={
            **TEST_USER,
            "name": "   ",
        },
    )

    assert response.status_code == 422


# ==========================================
# LOGIN TESTS
# ==========================================


def test_login_success(
    client,
    registered_user,
):
    response = login(client)

    assert response.status_code == 200

    data = response.json()

    assert "access_token" in data
    assert data["token_type"] == "bearer"

    assert "refresh_token" not in data
    assert "password" not in data
    assert "hashed_password" not in data

    payload = decode_access_token(
        data["access_token"]
    )

    assert payload is not None
    assert payload["sub"] == registered_user["id"]
    assert payload["type"] == "access"


def test_login_secure_cookie(
    client,
    registered_user,
):
    response = login(client)

    assert response.status_code == 200

    cookie = response.headers[
        "set-cookie"
    ].lower()

    assert "refresh_token=" in cookie
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie
    assert "max-age=604800" in cookie
    assert "path=/api/v1/auth/refresh" in cookie

    assert response.headers[
        "cache-control"
    ] == "no-store"

    assert client.cookies.get(
        "refresh_token"
    ) is not None


def test_login_refresh_token_is_hashed(
    client,
    registered_user,
    test_db,
):
    response = login(client)

    assert response.status_code == 200

    raw_token = client.cookies.get(
        "refresh_token"
    )

    with test_db() as db:
        record = db.query(
            RefreshToken
        ).one()

        assert record.user_id == registered_user["id"]

        assert record.token_hash != raw_token

        assert record.token_hash == hash_refresh_token(
            raw_token
        )

        assert record.revoked_at is None


def test_login_wrong_password(
    client,
    registered_user,
):
    response = client.post(
        LOGIN_URL,
        json={
            "email": TEST_USER["email"],
            "password": "Wrong@123",
        },
    )

    assert response.status_code == 401

    assert response.json()["detail"] == (
        "Invalid email or password"
    )

    assert "set-cookie" not in response.headers


def test_login_unknown_user(client):
    response = client.post(
        LOGIN_URL,
        json={
            "email": "unknown@example.com",
            "password": "Secure@123",
        },
    )

    assert response.status_code == 401

    assert response.json()["detail"] == (
        "Invalid email or password"
    )

    assert "set-cookie" not in response.headers


def test_login_case_insensitive_email(
    client,
    registered_user,
):
    response = client.post(
        LOGIN_URL,
        json={
            "email": "DEVELOPER@EXAMPLE.COM",
            "password": TEST_USER["password"],
        },
    )

    assert response.status_code == 200


def test_login_invalid_input_is_safe(client):
    response = client.post(
        LOGIN_URL,
        json={
            "email": "invalid-email",
            "password": "Sensitive@123",
        },
    )

    assert response.status_code == 422

    assert "Sensitive@123" not in response.text

    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error


def test_login_access_token_expiration(
    client,
    registered_user,
):
    response = login(client)

    assert response.status_code == 200

    payload = decode_access_token(
        response.json()["access_token"]
    )

    assert payload is not None

    assert (
        payload["exp"] - payload["iat"]
        == ACCESS_TOKEN_EXPIRE_MINUTES * 60
    )

    expired_token = create_access_token(
        user_id=registered_user["id"],
        expires_delta=timedelta(seconds=-10),
    )

    assert decode_access_token(
        expired_token
    ) is None


def test_login_invalid_access_token():
    assert decode_access_token(
        "invalid.jwt.token"
    ) is None


# ==========================================
# REFRESH TOKEN TESTS
# ==========================================


def test_login_refresh_rotation(
    client,
    registered_user,
    test_db,
):
    login_response = login(client)

    assert login_response.status_code == 200

    old_access_token = login_response.json()[
        "access_token"
    ]

    old_refresh_token = client.cookies.get(
        "refresh_token"
    )

    refresh_response = client.post(
        REFRESH_URL
    )

    assert refresh_response.status_code == 200

    new_access_token = refresh_response.json()[
        "access_token"
    ]

    new_refresh_token = client.cookies.get(
        "refresh_token"
    )

    assert new_access_token != old_access_token
    assert new_refresh_token != old_refresh_token

    payload = decode_access_token(
        new_access_token
    )

    assert payload is not None
    assert payload["sub"] == registered_user["id"]

    assert "refresh_token" not in refresh_response.json()

    cookie = refresh_response.headers[
        "set-cookie"
    ].lower()

    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie

    with test_db() as db:
        old_record = (
            db.query(RefreshToken)
            .filter(
                RefreshToken.token_hash
                == hash_refresh_token(
                    old_refresh_token
                )
            )
            .one()
        )

        new_record = (
            db.query(RefreshToken)
            .filter(
                RefreshToken.token_hash
                == hash_refresh_token(
                    new_refresh_token
                )
            )
            .one()
        )

        assert old_record.revoked_at is not None
        assert new_record.revoked_at is None

        assert (
            old_record.user_id
            == new_record.user_id
        )


def test_login_refresh_reuse_rejected(
    client,
    registered_user,
):
    assert login(client).status_code == 200

    old_token = client.cookies.get(
        "refresh_token"
    )

    first_refresh = client.post(
        REFRESH_URL
    )

    assert first_refresh.status_code == 200

    new_token = client.cookies.get(
        "refresh_token"
    )

    # Attempt to reuse the revoked token.
    client.cookies.clear()

    response = client.post(
        REFRESH_URL,
        headers={
            "Cookie": f"refresh_token={old_token}"
        },
    )

    assert response.status_code == 401

    # The newly rotated token must still work.
    response = client.post(
        REFRESH_URL,
        headers={
            "Cookie": f"refresh_token={new_token}"
        },
    )

    assert response.status_code == 200


def test_login_refresh_without_cookie(client):
    response = client.post(
        REFRESH_URL
    )

    assert response.status_code == 401


def test_login_refresh_invalid_cookie(client):
    response = client.post(
        REFRESH_URL,
        headers={
            "Cookie": "refresh_token=invalid-token"
        },
    )

    assert response.status_code == 401


def test_login_refresh_expired_cookie(
    client,
    registered_user,
    test_db,
):
    assert login(client).status_code == 200

    raw_token = client.cookies.get(
        "refresh_token"
    )

    with test_db() as db:
        record = (
            db.query(RefreshToken)
            .filter(
                RefreshToken.token_hash
                == hash_refresh_token(raw_token)
            )
            .one()
        )

        record.expires_at = (
            datetime.now(timezone.utc)
            - timedelta(seconds=10)
        ).replace(tzinfo=None)

        db.commit()

    response = client.post(
        REFRESH_URL
    )

    assert response.status_code == 401


def test_login_multiple_sessions(
    client,
    registered_user,
    test_db,
):
    assert login(client).status_code == 200

    first_token = client.cookies.get(
        "refresh_token"
    )

    assert login(client).status_code == 200

    second_token = client.cookies.get(
        "refresh_token"
    )

    assert first_token != second_token

    with test_db() as db:
        active_tokens = (
            db.query(RefreshToken)
            .filter(
                RefreshToken.revoked_at.is_(None)
            )
            .count()
        )

        assert active_tokens == 2

    client.cookies.clear()

    response = client.post(
        REFRESH_URL,
        headers={
            "Cookie": f"refresh_token={first_token}"
        },
    )

    assert response.status_code == 200

    client.cookies.clear()

    response = client.post(
        REFRESH_URL,
        headers={
            "Cookie": f"refresh_token={second_token}"
        },
    )

    assert response.status_code == 200

# ==========================================
# ROUTE PROTECTION TESTS
# ==========================================


@pytest.mark.parametrize("method, endpoint", [
    ("POST", "/api/v1/workspaces"),
    ("GET", "/api/v1/workspaces"),
    ("POST", "/api/v1/projects"),
    ("GET", "/api/v1/projects"),
    ("POST", "/api/v1/tasks"),
    ("GET", "/api/v1/tasks"),
    ("GET", "/api/v1/projects/test-id/tasks"),
    ("PATCH", "/api/v1/tasks/test-id"),
    ("DELETE", "/api/v1/tasks/test-id"),
    ("POST", "/api/v1/tasks/test-id/restore"),
    ("POST", "/api/v1/tasks/test-id/subtasks"),
    ("PATCH", "/api/v1/subtasks/test-id"),
])
def test_protected_routes_without_token(client, method, endpoint):
    kwargs = {"json": {}} if method in ("POST", "PATCH") else {}
    response = client.request(method, endpoint, **kwargs)
    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


def test_protected_routes_valid_token(client, registered_user):
    response = login(client)
    assert response.status_code == 200
    token = response.json()["access_token"]
    response = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


def test_protected_routes_invalid_token(client):
    response = client.get("/api/v1/projects", headers={"Authorization": "Bearer invalid-token"})
    assert response.status_code == 401


def test_protected_routes_expired_token(client, registered_user):
    token = create_access_token(user_id=registered_user["id"], expires_delta=timedelta(seconds=-10))
    response = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_protected_routes_unknown_user(client):
    token = create_access_token(user_id="non-existent-user")
    response = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_protected_routes_reject_refresh_token(client, registered_user):
    response = login(client)
    assert response.status_code == 200
    token = client.cookies.get("refresh_token")
    assert token is not None
    response = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
