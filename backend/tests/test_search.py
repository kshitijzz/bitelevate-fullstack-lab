"""PostgreSQL-only tests for stemming, highlighting, filters and permissions.

Set TEST_DATABASE_URL to a dedicated sprintpulse_test PostgreSQL database.
Each test uses an isolated, temporary schema and never clears public tables.
"""
import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.database import get_db
from app.main import app
from app.models import Base


@pytest.fixture
def postgres_client(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL search tests")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or parsed.database != "sprintpulse_test":
        pytest.fail("TEST_DATABASE_URL must target PostgreSQL sprintpulse_test")

    # A separate schema protects even pre-existing test database records.
    schema = "fts_test_" + uuid4().hex
    admin = create_engine(url)
    test_engine = None
    created = False
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        test_engine = create_engine(
            url,
            connect_args={"options": f"-csearch_path={schema}"},
        )
        Base.metadata.create_all(test_engine)

        # Exercise the actual migration, not an unrelated hand-written index.
        versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
        files = list(versions.glob("b50418340ed4_*.py"))
        assert len(files) == 1, "Cannot find the GIN migration"
        spec = importlib.util.spec_from_file_location("fts_migration", files[0])
        assert spec is not None and spec.loader is not None
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with test_engine.begin() as connection:
            context = MigrationContext.configure(connection)
            with Operations.context(context):
                migration.upgrade()

        factory = sessionmaker(
            bind=test_engine, autocommit=False, autoflush=False
        )

        def override_get_db():
            with factory() as db:
                yield db

        monkeypatch.setenv(
            "JWT_SECRET_KEY", "test-only-secret-key-for-authentication-123456789"
        )
        monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)

        with TestClient(app, base_url="https://testserver") as client:
            yield client, test_engine
    finally:
        if test_engine is not None:
            test_engine.dispose()
        try:
            if created:
                with admin.begin() as conn:
                    conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        finally:
            admin.dispose()


def login(client, email):
    credentials = {"email": email, "password": "TestSearch@123"}
    response = client.post(
        "/api/v1/auth/register",
        json={"name": "Search Tester", **credentials},
    )
    assert response.status_code == 201, response.text
    response = client.post("/api/v1/auth/login", json=credentials)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_project(client, headers, name="Search project"):
    ws = client.post(
        "/api/v1/workspaces", headers=headers,
        json={"name": name, "slug": uuid4().hex},
    )
    assert ws.is_success, ws.text
    project = client.post(
        "/api/v1/projects", headers=headers,
        json={"name": name, "client_name": "Test Client", "workspace_id": ws.json()["id"]},
    )
    assert project.is_success, project.text
    return project.json()["id"]


def create_task(client, headers, project_id, title, **extras):
    response = client.post(
        "/api/v1/tasks", headers=headers,
        json={"title": title, "project_id": project_id, **extras},
    )
    assert response.is_success, response.text
    return response.json()


def search(client, headers, **params):
    response = client.get("/api/v1/tasks/search", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_search_stemming_and_highlighting(postgres_client):
    client, engine = postgres_client
    headers = login(client, "search@example.com")
    project = create_project(client, headers)
    title_match = create_task(client, headers, project, "Deploy to AWS", priority="HIGH")
    description_match = create_task(
        client, headers, project, "Configure Docker",
        description="Prepare containers for deploying services.",
    )
    create_task(client, headers, project, "Fix login bug")
    create_task(client, headers, project, "Deployment Pipeline", labels=["devops"])

    results = search(client, headers, q="deploying", highlight="true")
    assert {task["title"] for task in results} == {
        "Deploy to AWS", "Configure Docker", "Deployment Pipeline"
    }
    by_id = {task["id"]: task for task in results}
    title_parts = by_id[title_match["id"]]["search_highlight"]["title"]
    assert "".join(part["text"] for part in title_parts) == "Deploy to AWS"
    assert any(part["matched"] and part["text"].lower() == "deploy" for part in title_parts)
    description_parts = by_id[description_match["id"]]["search_highlight"]["description"]
    assert any(part["matched"] and "deploying" in part["text"].lower() for part in description_parts)

    # The migration created a real PostgreSQL GIN index.
    with engine.connect() as conn:
        index_def = conn.execute(text("""
            SELECT indexdef FROM pg_indexes
            WHERE schemaname = current_schema()
            AND indexname = 'ix_tasks_fulltext_search'
        """)).scalar_one()
        assert "using gin" in index_def.lower()


def test_search_filters_and_empty_results(postgres_client):
    client, _ = postgres_client
    headers = login(client, "filters@example.com")
    project = create_project(client, headers)
    high = create_task(
        client, headers, project, "Deploy to AWS",
        priority="HIGH", labels=["devops"],
    )
    create_task(client, headers, project, "Deployment pipeline", priority="LOW")
    assert [task["id"] for task in search(
        client, headers, q="deploying", priority="HIGH", labels="devops"
    )] == [high["id"]]
    assert search(client, headers, q="xyzunmatched123") == []
    assert search(client, headers, q="the") == []
    assert search(client, headers, q="   ") == []
    assert client.get("/api/v1/tasks/search", headers=headers, params={"q": ""}).status_code == 422
    assert len(search(client, headers, q="deploy", limit=1)) == 1


def test_search_excludes_deleted_and_unauthorized_tasks(postgres_client):
    client, _ = postgres_client
    first = login(client, "first@example.com")
    first_project = create_project(client, first, "First project")
    allowed = create_task(client, first, first_project, "Deploy to AWS")
    removed = create_task(client, first, first_project, "Deploy old service")
    response = client.delete("/api/v1/tasks/" + removed["id"], headers=first)
    assert response.status_code == 204

    second = login(client, "second@example.com")
    second_project = create_project(client, second, "Private project")
    create_task(client, second, second_project, "Deploy private service")

    client.cookies.clear()
    results = search(client, first, q="deploying")
    assert [task["id"] for task in results] == [allowed["id"]]
    assert client.get(
        "/api/v1/tasks/search",
        headers=first,
        params={"q": "deploy", "project_id": second_project},
    ).status_code in {403, 404}
    assert client.get("/api/v1/tasks/search", params={"q": "deploy"}).status_code == 401


def test_search_database_execution_time(postgres_client):
    """Benchmark an authorized SQL search on a representative 500-task board."""
    import json
    from statistics import median

    client, engine = postgres_client
    headers = login(client, "benchmark@example.com")
    project = create_project(client, headers)
    create_task(client, headers, project, "Deploy to AWS")
    with engine.begin() as conn:
        user_id = conn.execute(text(
            "SELECT user_id FROM project_members WHERE project_id=:project"
        ), {"project": project}).scalar_one()
        conn.execute(text("""
            INSERT INTO tasks (id, title, status, priority, project_id,
                               created_at, updated_at, labels, version)
            SELECT 'benchmark-' || n, 'Routine task ' || n, 'TODO', 'MEDIUM',
                   :project, now(), now(), '[]', 1
            FROM generate_series(1, 499) AS n
        """), {"project": project})
        conn.execute(text("ANALYZE tasks"))

        statement = text("""
            EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
            SELECT t.id, t.title,
                ts_rank(
                    to_tsvector('english', t.title || ' ' || coalesce(t.description, '')),
                    plainto_tsquery('english', :q)
                ) AS rank
            FROM tasks t
            JOIN project_members pm ON pm.project_id = t.project_id
            WHERE pm.user_id = :user_id
                AND pm.role IN ('ADMIN', 'PROJECT_MANAGER', 'MEMBER', 'VIEWER')
                AND t.deleted_at IS NULL
                AND to_tsvector('english', t.title || ' ' || coalesce(t.description, ''))
                    @@ plainto_tsquery('english', :q)
            ORDER BY rank DESC, t.id ASC
            LIMIT 100
        """)
        durations = []
        for _ in range(6):
            plan = conn.execute(statement, {"q": "deploying", "user_id": user_id}).scalar_one()
            if isinstance(plan, str):
                plan = json.loads(plan)
            durations.append(float(plan[0]["Execution Time"]))
        warm_median = median(durations[1:])
        print(f"\n500-task SQL search median (warm): {warm_median:.3f} ms")
        print(json.dumps(plan[0]["Plan"], indent=2, default=str))
        # Hardware varies: opt in to a hard latency assertion when benchmarking.
        if os.getenv("STRICT_SEARCH_PERFORMANCE") == "1":
            assert warm_median < 5.0, "Warm median SQL execution did not reach 5 ms"
