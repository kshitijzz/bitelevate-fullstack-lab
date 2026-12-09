import uuid
from fastapi.testclient import TestClient
from app.main import app


def test_health():
    with TestClient(app) as client:
        res = client.get('/health')
        assert res.status_code == 200
        assert res.json()['status'] == 'ok'


def test_workspace_project_task_flow(authenticated_client):
    client = authenticated_client
    ws = client.post('/api/v1/workspaces', json={'name': 'Acme SaaS', 'slug': f'acme-saas-{uuid.uuid4().hex[:8]}'})
    assert ws.status_code == 200, ws.text
    project = client.post('/api/v1/projects', json={'name': 'Mobile Redesign', 'client_name': 'Acme Client', 'description': 'Redesign iOS/Android apps', 'workspace_id': ws.json()['id']})
    assert project.status_code == 200, project.text
    task = client.post('/api/v1/tasks', json={'title': 'Setup OAuth2 Flow', 'status': 'TODO', 'project_id': project.json()['id']})
    assert task.status_code == 200, task.text
    updated = client.patch(f"/api/v1/tasks/{task.json()['id']}", json={'status': 'IN_PROGRESS'})
    assert updated.status_code == 200, updated.text
    assert updated.json()['status'] == 'IN_PROGRESS'
