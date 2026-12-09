import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.main import app
from app.database import get_db
from app.models import Base

@pytest.fixture
def regression_db():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield factory
    finally:
        engine.dispose()

@pytest.fixture
def authenticated_client(regression_db, monkeypatch):
    monkeypatch.setenv('JWT_SECRET_KEY', 'test-only-secret-key-for-authentication-123456789')
    def override_get_db():
        with regression_db() as db:
            yield db
    monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)
    with TestClient(app, base_url='https://testserver') as client:
        credentials = {'email': 'regression@example.com', 'password': 'Secure@123'}
        registered = client.post('/api/v1/auth/register', json={'name': 'Regression Tester', **credentials})
        assert registered.status_code == 201, registered.text
        login = client.post('/api/v1/auth/login', json=credentials)
        assert login.status_code == 200, login.text
        client.headers['Authorization'] = f"Bearer {login.json()['access_token']}"
        yield client
