import time
import uuid
from app.models import Workspace, Project, Task, TaskStatus


def create_test_project(regression_db):
    with regression_db() as db:
        workspace = Workspace(name='Pagination Test Workspace', slug=f'pagination-{uuid.uuid4().hex[:8]}')
        db.add(workspace)
        db.flush()
        project = Project(name='Pagination Test Project', client_name='Test Client', description='Testing cursor pagination', workspace_id=workspace.id)
        db.add(project)
        db.commit()
        return project.id


def seed_tasks(regression_db, project_id, count):
    with regression_db() as db:
        db.add_all([Task(id=str(uuid.uuid4()), title=f'Test Task {i}', status=TaskStatus.TODO, project_id=project_id) for i in range(count)])
        db.commit()


def test_cursor_pagination(authenticated_client, regression_db):
    client = authenticated_client
    project_id = create_test_project(regression_db)
    seed_tasks(regression_db, project_id, 45)
    url = f'/api/v1/projects/{project_id}/tasks'
    first = client.get(url, params={'limit': 20})
    assert first.status_code == 200, first.text
    a = first.json()
    assert len(a['items']) == 20
    assert a['has_more'] is True
    assert a['next_cursor'] is not None
    second = client.get(url, params={'cursor': a['next_cursor'], 'limit': 20})
    assert second.status_code == 200, second.text
    b = second.json()
    assert len(b['items']) == 20
    assert b['has_more'] is True
    third = client.get(url, params={'cursor': b['next_cursor'], 'limit': 20})
    assert third.status_code == 200, third.text
    c = third.json()
    assert len(c['items']) == 5
    assert c['has_more'] is False
    assert c['next_cursor'] is None
    ids = [task['id'] for page in (a,b,c) for task in page['items']]
    assert len(ids) == 45
    assert len(set(ids)) == 45


def test_pagination_performance_5000_tasks(authenticated_client, regression_db):
    project_id = create_test_project(regression_db)
    seed_tasks(regression_db, project_id, 5000)
    start = time.perf_counter()
    response = authenticated_client.get(f'/api/v1/projects/{project_id}/tasks', params={'limit': 20})
    elapsed = time.perf_counter() - start
    assert response.status_code == 200, response.text
    assert len(response.json()['items']) == 20
    print(f'\nPagination request time: {elapsed * 1000:.2f} ms')
    assert elapsed < 0.01, f'Expected under 10 ms, got {elapsed * 1000:.2f} ms'
