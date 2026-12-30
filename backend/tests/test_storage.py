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
import os
import time

from datetime import datetime, timezone
from unittest.mock import Mock
from urllib.parse import urlparse, parse_qs

import httpx

from botocore.exceptions import BotoCoreError, ClientError
from fastapi.testclient import TestClient

from app.main import app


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

def test_presigned_url_default_expiration(monkeypatch):
    client = Mock()

    client.generate_presigned_url.return_value = (
        "https://storage.example.com/signed-download"
    )

    monkeypatch.setattr(
        storage,
        "get_presigned_s3_client",
        lambda: client,
    )

    result = storage.generate_presigned_url(
        "tasks/test/screenshot.png",
        filename="screenshot.png",
    )

    assert result == (
        "https://storage.example.com/signed-download"
    )

    client.generate_presigned_url.assert_called_once_with(
        ClientMethod="get_object",
        Params={
            "Bucket": storage.get_bucket_name(),
            "Key": "tasks/test/screenshot.png",
            "ResponseContentDisposition": (
                "attachment; filename*=UTF-8''screenshot.png"
            ),
            "ResponseCacheControl": "private, no-store",
        },
        ExpiresIn=900,
        HttpMethod="GET",
    )

@pytest.mark.parametrize(
    "expires_in",
    [0, -1, 901, 3600],
)
def test_presigned_invalid_expiration(expires_in):
    with pytest.raises(ValueError):
        storage.generate_presigned_url(
            "tasks/test/screenshot.png",
            expires_in=expires_in,
        )

@pytest.fixture
def attachment_record(task_id, regression_db):
    with regression_db() as db:
        user = db.query(User).filter_by(
            email="regression@example.com"
        ).one()

        attachment = TaskAttachment(
            task_id=task_id,
            uploaded_by=user.id,
            filename="screenshot.png",
            object_key=f"tasks/{task_id}/{uuid4()}.png",
            content_type="image/png",
            size_bytes=100,
        )

        db.add(attachment)
        db.flush()

        result = {
            "id": attachment.id,
            "task_id": attachment.task_id,
            "object_key": attachment.object_key,
            "filename": attachment.filename,
        }

        db.commit()

        return result

@pytest.mark.parametrize(
    "role",
    [
        ProjectRole.ADMIN.value,
        ProjectRole.PROJECT_MANAGER.value,
        ProjectRole.MEMBER.value,
        ProjectRole.VIEWER.value,
    ],
)
def test_presigned_authorized_member(
    authenticated_client,
    attachment_record,
    regression_db,
    monkeypatch,
    role,
):
    with regression_db() as db:
        task = db.get(
            Task,
            attachment_record["task_id"],
        )

        membership = db.query(ProjectMember).filter_by(
            project_id=task.project_id,
        ).one()

        membership.role = role
        db.commit()

    signer = Mock(
        return_value="https://storage.example.com/signed"
    )

    monkeypatch.setattr(
        storage,
        "generate_presigned_url",
        signer,
    )

    response = authenticated_client.get(
        f"/api/v1/tasks/{attachment_record['task_id']}"
        f"/attachments/{attachment_record['id']}/download"
    )

    assert response.status_code == 200, response.text

    assert response.json() == {
        "url": "https://storage.example.com/signed",
        "expires_in": 900,
    }

    assert "no-store" in response.headers["cache-control"]

    signer.assert_called_once_with(
        file_key=attachment_record["object_key"],
        expires_in=900,
        filename=attachment_record["filename"],
    )

def test_presigned_unauthenticated_rejected(
    attachment_record,
    monkeypatch,
):
    signer = Mock()

    monkeypatch.setattr(
        storage,
        "generate_presigned_url",
        signer,
    )

    with TestClient(
        app,
        base_url="https://testserver",
    ) as client:
        response = client.get(
            f"/api/v1/tasks/{attachment_record['task_id']}"
            f"/attachments/{attachment_record['id']}/download"
        )

    assert response.status_code == 401
    signer.assert_not_called()

def test_presigned_non_member_rejected(
    authenticated_client,
    attachment_record,
    regression_db,
    monkeypatch,
):
    signer = Mock()

    monkeypatch.setattr(
        storage,
        "generate_presigned_url",
        signer,
    )

    # Remove the authenticated user's membership.
    with regression_db() as db:
        task = db.get(
            Task,
            attachment_record["task_id"],
        )

        db.query(ProjectMember).filter_by(
            project_id=task.project_id,
        ).delete()

        db.commit()

    response = authenticated_client.get(
        f"/api/v1/tasks/{attachment_record['task_id']}"
        f"/attachments/{attachment_record['id']}/download"
    )

    assert response.status_code == 403, response.text

    signer.assert_not_called()

def test_presigned_wrong_task_rejected(
    authenticated_client,
    attachment_record,
    regression_db,
    monkeypatch,
):
    signer = Mock()

    monkeypatch.setattr(
        storage,
        "generate_presigned_url",
        signer,
    )

    with regression_db() as db:
        original_task = db.get(
            Task,
            attachment_record["task_id"],
        )

        another_task = Task(
            title="Another task",
            project_id=original_task.project_id,
        )

        db.add(another_task)
        db.flush()

        another_task_id = another_task.id

        db.commit()

    response = authenticated_client.get(
        f"/api/v1/tasks/{another_task_id}"
        f"/attachments/{attachment_record['id']}/download"
    )

    assert response.status_code == 404, response.text

    signer.assert_not_called()

def test_presigned_deleted_task_rejected(
    authenticated_client,
    attachment_record,
    regression_db,
    monkeypatch,
):
    signer = Mock()

    monkeypatch.setattr(
        storage,
        "generate_presigned_url",
        signer,
    )

    with regression_db() as db:
        task = db.get(
            Task,
            attachment_record["task_id"],
        )

        task.deleted_at = datetime.now(
            timezone.utc
        ).replace(tzinfo=None)

        db.commit()

    response = authenticated_client.get(
        f"/api/v1/tasks/{attachment_record['task_id']}"
        f"/attachments/{attachment_record['id']}/download"
    )

    assert response.status_code == 404

    signer.assert_not_called()

@pytest.mark.skipif(
    os.getenv("RUN_S3_INTEGRATION_TESTS") != "1",
    reason="Requires running MinIO or S3 integration storage",
)
def test_presigned_expired_url_rejected():
    client = storage.get_s3_client()
    bucket = storage.get_bucket_name()

    object_key = (
        f"integration-tests/{uuid4()}.png"
    )

    data = png_bytes()

    # Upload a temporary test object.
    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=data,
        ContentType="image/png",
    )

    try:
        # Verify that the default expiration is 900 seconds.
        default_url = storage.generate_presigned_url(
            object_key
        )

        query = parse_qs(
            urlparse(default_url).query
        )

        assert query["X-Amz-Expires"] == ["900"]

        with httpx.Client(timeout=10.0) as http:
            # Verify unsigned access is rejected.
            parsed = urlparse(default_url)

            unsigned_url = parsed._replace(
                query="",
                fragment="",
            ).geturl()

            unsigned_response = http.get(unsigned_url)

            assert unsigned_response.status_code == 403

            # Generate a short-lived URL for testing.
            signed_url = storage.generate_presigned_url(
                object_key,
                expires_in=5,
                filename="test.png",
            )

            query = parse_qs(
                urlparse(signed_url).query
            )

            assert query["X-Amz-Expires"] == ["5"]

            # URL must work before expiration.
            valid_response = http.get(signed_url)

            assert valid_response.status_code == 200
            assert valid_response.content == data

            # Wait until the URL has expired.
            time.sleep(7)

            expired_response = http.get(signed_url)

            assert expired_response.status_code == 403

            assert "expired" in expired_response.text.lower()

    finally:
        # Always clean up the temporary object.
        client.delete_object(
            Bucket=bucket,
            Key=object_key,
        )

