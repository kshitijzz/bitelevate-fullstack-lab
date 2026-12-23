from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image
from starlette.datastructures import Headers

from app.core import storage
from app.models import (
    Project,
    ProjectMember,
    ProjectRole,
    Task,
    TaskAttachment,
    User,
    Workspace,
)


def make_upload(data, mime):
    return UploadFile(
        file=BytesIO(data),
        filename="attachment",
        headers=Headers({"content-type": mime}),
    )


def png_bytes():
    output = BytesIO()
    Image.new("RGB", (4, 4), "purple").save(output, format="PNG")
    return output.getvalue()


def test_file_size_limit_rejection():
    upload = make_upload(
        b"x" * (storage.MAX_FILE_SIZE + 1),
        "image/png",
    )
    try:
        with pytest.raises(HTTPException) as exc:
            storage.validate_file(upload)
        assert exc.value.status_code == 413
    finally:
        upload.file.close()


def test_exact_size_limit_allowed():
    # PDF signature validation only; this is a size-boundary fixture.
    data = b"%PDF-" + b"x" * (storage.MAX_FILE_SIZE - 5)
    upload = make_upload(data, "application/pdf")
    try:
        assert storage.validate_file(upload) == (
            storage.MAX_FILE_SIZE, "application/pdf"
        )
        assert upload.file.tell() == 0
    finally:
        upload.file.close()


@pytest.mark.parametrize(
    "data,mime,expected",
    [
        (b"", "image/png", 400),
        (b"not an image", "image/png", 415),
        (b"not a pdf", "application/pdf", 415),
        (b"plain text", "text/plain", 415),
    ],
)
def test_invalid_file_rejection(data, mime, expected):
    upload = make_upload(data, mime)
    try:
        with pytest.raises(HTTPException) as exc:
            storage.validate_file(upload)
        assert exc.value.status_code == expected
    finally:
        upload.file.close()


def test_valid_image():
    data = png_bytes()
    upload = make_upload(data, "image/png")
    try:
        assert storage.validate_file(upload) == (
            len(data), "image/png"
        )
        assert upload.file.tell() == 0
    finally:
        upload.file.close()


@pytest.fixture
def task_id(authenticated_client, regression_db):
    # Seed a task in the isolated test database used by conftest.py.
    with regression_db() as db:
        user = db.query(User).filter_by(
            email="regression@example.com"
        ).one()
        workspace = Workspace(
            name="Storage test",
            slug=f"storage-{uuid4().hex}",
        )
        db.add(workspace)
        db.flush()
        project = Project(
            name="Attachment tests",
            client_name="Test client",
            workspace_id=workspace.id,
        )
        db.add(project)
        db.flush()
        db.add(ProjectMember(
            project_id=project.id,
            user_id=user.id,
            role=ProjectRole.ADMIN.value,
        ))
        task = Task(title="Upload a screenshot", project_id=project.id)
        db.add(task)
        db.flush()
        result = task.id
        db.commit()
        return result


def test_endpoint_rejects_oversized_file(
    authenticated_client, task_id, regression_db, monkeypatch
):
    def unexpected_upload(**kwargs):
        pytest.fail("Oversized files must not reach object storage")

    monkeypatch.setattr(storage, "upload_file", unexpected_upload)

    response = authenticated_client.post(
        f"/api/v1/tasks/{task_id}/attachments",
        files={
            "file": (
                "huge.png",
                b"x" * (storage.MAX_FILE_SIZE + 1),
                "image/png",
            ),
        },
    )
    assert response.status_code == 413, response.text
    with regression_db() as db:
        assert db.query(TaskAttachment).filter_by(task_id=task_id).count() == 0


def test_upload_records_metadata(
    authenticated_client, task_id, regression_db, monkeypatch
):
    calls = []

    def fake_upload(file, object_key, content_type, size_bytes):
        calls.append((file.read(), object_key, content_type, size_bytes))

    monkeypatch.setattr(storage, "upload_file", fake_upload)
    data = png_bytes()
    response = authenticated_client.post(
        f"/api/v1/tasks/{task_id}/attachments",
        files={"file": ("screenshot.png", data, "image/png")},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["filename"] == "screenshot.png"
    assert result["size_bytes"] == len(data)
    assert len(calls) == 1
    assert calls[0][0] == data

    with regression_db() as db:
        record = db.get(TaskAttachment, result["id"])
        assert record is not None
        assert record.object_key == calls[0][1]
        assert record.task_id == task_id

    listed = authenticated_client.get(
        f"/api/v1/tasks/{task_id}/attachments"
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["id"] == result["id"]
