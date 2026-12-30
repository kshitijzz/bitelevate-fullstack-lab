import pytest

from fastapi.testclient import TestClient

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.database import get_db
from app.models import Base

from unittest.mock import Mock


@pytest.fixture(autouse=True)
def mock_welcome_notification(monkeypatch):
    """
    Prevent regular API tests from publishing
    real Celery tasks to Redis.
    """

    mock_delay = Mock()

    monkeypatch.setattr(
        "app.api.v1.endpoints.auth."
        "send_welcome_notification.delay",
        mock_delay,
    )

    return mock_delay

@pytest.fixture
def regression_db():
    engine = create_engine(
        "sqlite://",
        connect_args={
            "check_same_thread": False
        },
        poolclass=StaticPool,
    )

    # Enable foreign key enforcement for tests
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(
        dbapi_connection,
        connection_record,
    ):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    factory = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )

    Base.metadata.create_all(bind=engine)

    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def authenticated_client(
    regression_db,
    monkeypatch,
):
    monkeypatch.setenv(
        "JWT_SECRET_KEY",
        "test-only-secret-key-for-authentication-123456789",
    )

    def override_get_db():
        with regression_db() as db:
            yield db

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        override_get_db,
    )

    with TestClient(
        app,
        base_url="https://testserver",
    ) as client:

        credentials = {
            "email": "regression@example.com",
            "password": "Secure@123",
        }

        registered = client.post(
            "/api/v1/auth/register",
            json={
                "name": "Regression Tester",
                **credentials,
            },
        )

        assert registered.status_code == 201, registered.text

        login = client.post(
            "/api/v1/auth/login",
            json=credentials,
        )

        assert login.status_code == 200, login.text

        client.headers["Authorization"] = (
            f"Bearer {login.json()['access_token']}"
        )

        yield client

@pytest.fixture(autouse=True)
def mock_assignment_notification(monkeypatch):
    """Prevent tests from publishing real email jobs."""

    monkeypatch.setenv("EMAIL_ENABLED", "false")

    mock_delay = Mock()

    monkeypatch.setattr(
        "app.main.dispatch_task_assignment_email.delay",
        mock_delay,
    )

    return mock_delay