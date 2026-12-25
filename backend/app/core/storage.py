import os
from functools import lru_cache
from typing import BinaryIO
from uuid import uuid4

from urllib.parse import quote

import boto3
from botocore.config import Config
from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from app.core import config


MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
PRESIGNED_URL_EXPIRATION = 900

ALLOWED_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
}

IMAGE_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}


@lru_cache(maxsize=1)
def get_s3_client():
    options = {
        "region_name": os.getenv("S3_REGION", "us-east-1"),
        "config": Config(
            signature_version="s3v4",
            retries={
                "max_attempts": 3,
                "mode": "standard",
            },
            connect_timeout=5,
            read_timeout=30,
            s3={"addressing_style": "path"},
        ),
    }

    endpoint = os.getenv("S3_ENDPOINT_URL")

    if endpoint:
        options["endpoint_url"] = endpoint

    access_key = os.getenv("S3_ACCESS_KEY")
    secret_key = os.getenv("S3_SECRET_KEY")

    if access_key or secret_key:
        options["aws_access_key_id"] = access_key
        options["aws_secret_access_key"] = secret_key

    return boto3.client("s3", **options)


def get_bucket_name() -> str:
    return os.getenv(
        "S3_BUCKET_NAME",
        "sprintpulse-attachments",
    )


def validate_file(file: UploadFile) -> tuple[int, str]:
    stream = file.file

    # Determine file size without loading it into memory.
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)

    if size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="File size exceeds the 10 MB limit",
        )

    if size == 0:
        raise HTTPException(
            status_code=400,
            detail="Empty files are not allowed",
        )

    declared_type = file.content_type

    if declared_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Only JPEG, PNG, WEBP, GIF and PDF files are allowed",
        )

    try:
        if declared_type == "application/pdf":
            # Verify the PDF file signature.
            if stream.read(5) != b"%PDF-":
                raise HTTPException(
                    status_code=415,
                    detail="Invalid PDF file",
                )

            actual_type = "application/pdf"

        else:
            with Image.open(stream) as image:
                actual_type = IMAGE_FORMATS.get(image.format)

                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise HTTPException(
                        status_code=415,
                        detail="Image dimensions are too large",
                    )

                image.verify()

        if actual_type != declared_type:
            raise HTTPException(
                status_code=415,
                detail="File content does not match its MIME type",
            )

        return size, actual_type

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        SyntaxError,
        ValueError,
    ):
        raise HTTPException(
            status_code=415,
            detail="Invalid or corrupted file",
        )

    finally:
        # Reset stream before uploading to S3.
        stream.seek(0)


def generate_object_key(
    task_id: str,
    content_type: str,
) -> str:
    extension = ALLOWED_MIME_TYPES[content_type]

    return f"tasks/{task_id}/{uuid4()}{extension}"


def upload_file(
    file: BinaryIO,
    object_key: str,
    content_type: str,
    size_bytes: int,
) -> None:
    file.seek(0)

    get_s3_client().put_object(
        Bucket=get_bucket_name(),
        Key=object_key,
        Body=file,
        ContentType=content_type,
        ContentLength=size_bytes,
    )


def download_file(object_key: str):
    return get_s3_client().get_object(
        Bucket=get_bucket_name(),
        Key=object_key,
    )


def delete_file(object_key: str) -> None:
    get_s3_client().delete_object(
        Bucket=get_bucket_name(),
        Key=object_key,
    )


@lru_cache(maxsize=1)
def get_presigned_s3_client():
    endpoint = os.getenv("S3_PUBLIC_ENDPOINT_URL")

    if not endpoint:
        return get_s3_client()

    options = {
        "endpoint_url": endpoint,
        "region_name": os.getenv("S3_REGION", "us-east-1"),
        "config": Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    }

    access_key = os.getenv("S3_ACCESS_KEY")
    secret_key = os.getenv("S3_SECRET_KEY")

    if access_key or secret_key:
        options["aws_access_key_id"] = access_key
        options["aws_secret_access_key"] = secret_key

    return boto3.client("s3", **options)


def generate_presigned_url(
    file_key: str,
    expires_in: int = PRESIGNED_URL_EXPIRATION,
    *,
    filename: str | None = None,
    inline: bool = False,
    content_type: str | None = None,
) -> str:
    """Generate a temporary GET URL for a private S3 object.

    Downloads remain the default. Only validated raster image types
    may be rendered inline; PDFs and other types are download-only.
    """
    if not file_key:
        raise ValueError("File key must not be empty")

    if not 1 <= expires_in <= PRESIGNED_URL_EXPIRATION:
        raise ValueError(
            "Expiration must be between 1 and 900 seconds"
        )

    if inline and content_type not in IMAGE_FORMATS.values():
        raise ValueError("Only supported raster images can be previewed")

    disposition = "inline" if inline else "attachment"

    if filename:
        encoded_filename = quote(filename, safe="")
        disposition = (
            f"{disposition}; filename*=UTF-8''{encoded_filename}"
        )

    params = {
        "Bucket": get_bucket_name(),
        "Key": file_key,
        "ResponseContentDisposition": disposition,
        "ResponseCacheControl": "private, no-store",
    }

    # The image MIME type comes from verified database metadata, not
    # a user-supplied query parameter.
    if inline:
        assert content_type is not None
        params["ResponseContentType"] = content_type

    return get_presigned_s3_client().generate_presigned_url(
        ClientMethod="get_object",
        Params=params,
        ExpiresIn=expires_in,
        HttpMethod="GET",
    )
