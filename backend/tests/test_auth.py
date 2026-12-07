
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.database import get_db
from app.models import Base, User
from app.core.security import hash_password, verify_password


REGISTER_URL = "/api/v1/auth/register"


@pytest.fixture
def test_db():
    # Isolated in-memory SQLite database
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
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

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_register_success(client):
    response = client.post(
        REGISTER_URL,
        json={
            "name": "Test Developer",
            "email": "developer@example.com",
            "password": "Secure@123",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["name"] == "Test Developer"
    assert data["email"] == "developer@example.com"
    assert "id" in data
    assert "created_at" in data

    # Sensitive fields must never be returned
    assert "password" not in data
    assert "hashed_password" not in data
    assert "Secure@123" not in response.text


def test_register_password_is_hashed(client, test_db):
    password = "Secure@123"

    response = client.post(
        REGISTER_URL,
        json={
            "name": "Test Developer",
            "email": "developer@example.com",
            "password": password,
        },
    )

    assert response.status_code == 201

    with test_db() as db:
        user = (
            db.query(User)
            .filter(User.email == "developer@example.com")
            .first()
        )

        assert user is not None
        assert user.hashed_password is not None

        # Password must not be stored as plaintext
        assert user.hashed_password != password

        # Verify bcrypt hash format
        assert user.hashed_password.startswith("$2b$")
        assert len(user.hashed_password) == 60

        # Correct password must verify
        assert verify_password(
            password, user.hashed_password
        ) is True

        # Incorrect password must fail
        assert verify_password(
            "Wrong@123", user.hashed_password
        ) is False

        # Stored hash must not appear in API response
        assert user.hashed_password not in response.text


def test_register_password_hash_uses_unique_salt():
    password = "Secure@123"

    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != password
    assert second_hash != password

    # Same password produces different salted hashes
    assert first_hash != second_hash

    assert verify_password(password, first_hash) is True
    assert verify_password(password, second_hash) is True

    assert verify_password("Wrong@123", first_hash) is False


def test_register_duplicate_email(client):
    payload = {
        "name": "Test Developer",
        "email": "developer@example.com",
        "password": "Secure@123",
    }

    first_response = client.post(
        REGISTER_URL,
        json=payload,
    )

    second_response = client.post(
        REGISTER_URL,
        json=payload,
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
        json={
            "name": "First Developer",
            "email": "developer@example.com",
            "password": "Secure@123",
        },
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
        "abc123",           # Too short
        "password123",      # Missing symbol
        "password@",        # Missing number
        "password123 ",     # Space is not a symbol
        "A" * 72 + "@1",    # Exceeds bcrypt byte limit
        "é" * 36 + "@1",    # Unicode exceeds byte limit
        "Secure@123\x00",   # Null character
    ],
)
def test_register_weak_password(client, test_db, password):
    response = client.post(
        REGISTER_URL,
        json={
            "name": "Test Developer",
            "email": "developer@example.com",
            "password": password,
        },
    )

    assert response.status_code == 422

    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error
        assert password not in error["msg"]

    # Invalid registration must not create a user
    with test_db() as db:
        assert db.query(User).count() == 0


def test_register_invalid_email(client):
    response = client.post(
        REGISTER_URL,
        json={
            "name": "Test Developer",
            "email": "invalid-email",
            "password": "Secure@123",
        },
    )

    assert response.status_code == 422


def test_register_empty_name(client):
    response = client.post(
        REGISTER_URL,
        json={
            "name": "   ",
            "email": "developer@example.com",
            "password": "Secure@123",
        },
    )

    assert response.status_code == 422
