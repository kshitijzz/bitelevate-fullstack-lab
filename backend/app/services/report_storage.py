
import hashlib
import hmac
import secrets

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from uuid import uuid4

from app.core.storage import (
    upload_file,
    delete_file,
    generate_presigned_url,
)

from app.models import ReportFormat


# ============================================================
# Configuration
# ============================================================

REPORT_TOKEN_EXPIRATION_SECONDS = 3600

REPORT_DOWNLOAD_URL_EXPIRATION_SECONDS = 900


REPORT_CONTENT_TYPES = {
    ReportFormat.CSV: "text/csv",
    ReportFormat.PDF: "application/pdf",
}


# ============================================================
# Storage metadata
# ============================================================

@dataclass(frozen=True)
class StoredReport:
    filename: str
    object_key: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class ReportDownloadToken:
    token: str
    token_hash: str
    expires_at: datetime


# ============================================================
# File storage utilities
# ============================================================

def generate_report_filename(
    report_id: str,
    report_format: ReportFormat,
) -> str:
    """Generate a safe report filename."""

    extension = report_format.value.lower()

    return f"sprint-report-{report_id}.{extension}"


def generate_report_object_key(
    project_id: str,
    report_id: str,
    report_format: ReportFormat,
) -> str:
    """Generate a unique object storage key."""

    extension = report_format.value.lower()

    return (
        f"reports/{project_id}/"
        f"{report_id}/{uuid4()}.{extension}"
    )


def store_generated_report(
    project_id: str,
    report_id: str,
    report_format: ReportFormat,
    report_data: bytes,
) -> StoredReport:
    """Upload generated report bytes to object storage."""

    if not report_data:
        raise ValueError("Generated report is empty")

    if report_format not in REPORT_CONTENT_TYPES:
        raise ValueError("Unsupported report format")

    if (
        report_format == ReportFormat.PDF
        and not report_data.startswith(b"%PDF-")
    ):
        raise ValueError("Invalid PDF report")

    filename = generate_report_filename(
        report_id,
        report_format,
    )

    object_key = generate_report_object_key(
        project_id,
        report_id,
        report_format,
    )

    content_type = REPORT_CONTENT_TYPES[
        report_format
    ]

    size_bytes = len(report_data)

    try:

        with BytesIO(report_data) as file:

            upload_file(
                file=file,
                object_key=object_key,
                content_type=content_type,
                size_bytes=size_bytes,
            )

    except Exception:

        # An upload may have reached storage even if
        # the client did not receive a success response.
        try:
            delete_file(object_key)
        except Exception:
            pass

        raise

    return StoredReport(
        filename=filename,
        object_key=object_key,
        content_type=content_type,
        size_bytes=size_bytes,
    )


def remove_generated_report(
    object_key: str,
) -> None:
    """Remove a generated report from object storage."""

    if not object_key.startswith("reports/"):
        raise ValueError("Invalid report object key")

    delete_file(object_key)


# ============================================================
# Secure download token utilities
# ============================================================

def hash_download_token(
    token: str,
) -> str:
    """Hash a download token using SHA-256."""

    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def generate_report_download_token() -> ReportDownloadToken:
    """Generate a cryptographically secure download token."""

    token = secrets.token_urlsafe(32)

    token_hash = hash_download_token(token)

    expires_at = datetime.now(
        timezone.utc
    ) + timedelta(
        seconds=REPORT_TOKEN_EXPIRATION_SECONDS
    )

    return ReportDownloadToken(
        token=token,
        token_hash=token_hash,
        expires_at=expires_at,
    )


def verify_report_download_token(
    token: str,
    stored_token_hash: str | None,
    expires_at: datetime | None,
) -> bool:
    """Verify token integrity and expiration."""

    if (
        not token
        or not stored_token_hash
        or expires_at is None
    ):
        return False

    # SQLite may return timezone-naive timestamps.
    if expires_at.tzinfo is None:

        expires_at = expires_at.replace(
            tzinfo=timezone.utc
        )

    now = datetime.now(timezone.utc)

    if now >= expires_at:
        return False

    provided_token_hash = hash_download_token(
        token
    )

    return hmac.compare_digest(
        provided_token_hash,
        stored_token_hash,
    )


# ============================================================
# Presigned report download
# ============================================================

def create_report_download_url(
    object_key: str,
    filename: str,
    *,
    expires_in: int = REPORT_DOWNLOAD_URL_EXPIRATION_SECONDS,
) -> str:
    """Generate a temporary report download URL."""

    if not object_key.startswith("reports/"):
        raise ValueError("Invalid report object key")

    if not filename:
        raise ValueError("Report filename is required")

    if not (
        1 <= expires_in
        <= REPORT_DOWNLOAD_URL_EXPIRATION_SECONDS
    ):
        raise ValueError("Invalid URL expiration")

    return generate_presigned_url(
        object_key,
        expires_in=expires_in,
        filename=filename,
    )
