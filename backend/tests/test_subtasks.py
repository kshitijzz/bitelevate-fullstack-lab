import uuid
import pytest

@pytest.fixture
def task_id(authenticated_client):
    client = authenticated_client
    ws = client.post('/api/v1/workspaces', json={'name': 'Subtask Test Workspace', 'slug': f'subtask-test-{uuid.uuid4().hex[:8]}'})
    assert ws.status_code == 200, ws.text
    project = client.post('/api/v1/projects', json={'name': 'Subtask Test Project', 'client_name': 'Test Client', 'description': 'Testing nested subtasks', 'workspace_id': ws.json()['id']})
    assert project.status_code == 200, project.text
    task = client.post('/api/v1/tasks', json={'title': 'Implement Authentication', 'status': 'TODO', 'project_id': project.json()['id']})
    assert task.status_code == 200, task.text
    return task.json()['id']


def test_create_subtask(authenticated_client, task_id):
    res = authenticated_client.post(f'/api/v1/tasks/{task_id}/subtasks', json={'title': 'Create login endpoint'})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data['title'] == 'Create login endpoint'
    assert data['is_completed'] is False
    assert data['task_id'] == task_id
    assert 'id' in data


def test_update_subtask(authenticated_client, task_id):
    client = authenticated_client
    res = client.post(f'/api/v1/tasks/{task_id}/subtasks', json={'title': 'Write unit tests'})
    assert res.status_code == 200, res.text
    for completed in (True, False):
        updated = client.patch(f"/api/v1/subtasks/{res.json()['id']}", json={'is_completed': completed})
        assert updated.status_code == 200, updated.text
        assert updated.json()['is_completed'] is completed


def test_nested_subtasks(authenticated_client, task_id):
    client = authenticated_client
    res = client.post(f'/api/v1/tasks/{task_id}/subtasks', json={'title': 'Design database schema'})
    assert res.status_code == 200, res.text
    subtask_id = res.json()['id']
    updated = client.patch(f'/api/v1/subtasks/{subtask_id}', json={'is_completed': True})
    assert updated.status_code == 200, updated.text
    tasks = client.get('/api/v1/tasks')
    assert tasks.status_code == 200, tasks.text
    task = next(t for t in tasks.json() if t['id'] == task_id)
    assert len(task['subtasks']) == 1
    assert task['subtasks'][0]['id'] == subtask_id
    assert task['subtasks'][0]['is_completed'] is True


def test_create_subtask_invalid_task(authenticated_client):
    res = authenticated_client.post('/api/v1/tasks/non-existent-task/subtasks', json={'title': 'Invalid subtask'})
    assert res.status_code == 404, res.text


def test_update_invalid_subtask(authenticated_client):
    res = authenticated_client.patch('/api/v1/subtasks/non-existent-subtask', json={'is_completed': True})
    assert res.status_code == 404, res.text


def test_empty_subtask_title(authenticated_client, task_id):
    res = authenticated_client.post(f'/api/v1/tasks/{task_id}/subtasks', json={'title': '   '})
    assert res.status_code == 422, res.text


def test_paginated_subtasks(authenticated_client, task_id):
    client = authenticated_client
    res = client.post(f'/api/v1/tasks/{task_id}/subtasks', json={'title': 'Test pagination'})
    assert res.status_code == 200, res.text
    tasks = client.get('/api/v1/tasks')
    assert tasks.status_code == 200, tasks.text
    task = next(t for t in tasks.json() if t['id'] == task_id)
    page = client.get(f"/api/v1/projects/{task['project_id']}/tasks?limit=10")
    assert page.status_code == 200, page.text
    item = next(t for t in page.json()['items'] if t['id'] == task_id)
    assert len(item['subtasks']) == 1
    assert item['subtasks'][0]['title'] == 'Test pagination'
