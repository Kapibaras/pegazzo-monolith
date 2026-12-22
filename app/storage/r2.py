import threading
from dataclasses import dataclass
from functools import cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config.constants import StorageConfig
from app.config.variables import R2
from app.utils.logging_config import logger

_client_lock = threading.Lock()


@cache
def build_client():
    """Create the R2 client once; ``build_client.cache_clear()`` drops it."""
    return boto3.client(
        "s3",
        endpoint_url=R2.ENDPOINT,
        aws_access_key_id=R2.ACCESS_KEY_ID,
        aws_secret_access_key=R2.SECRET_ACCESS_KEY,
        config=Config(
            signature_version="s3v4",
            connect_timeout=StorageConfig.CONNECT_TIMEOUT_SECONDS,
            read_timeout=StorageConfig.READ_TIMEOUT_SECONDS,
            retries={"mode": "standard", "max_attempts": StorageConfig.MAX_ATTEMPTS},
        ),
        region_name="auto",
    )


def _get_client():
    """Return the shared R2 client, created once under a lock (boto3 clients are thread-safe, creating them is not)."""
    with _client_lock:
        return build_client()


@dataclass(frozen=True)
class StoredObject:
    """Metadata of an object stored in R2."""

    size: int
    content_type: str | None
    etag: str | None = None


@dataclass(frozen=True)
class DownloadedDocument:
    """Content of a private document and the ETag of the version that was read."""

    data: bytes
    etag: str | None


_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


def generate_document_upload_url(
    key: str,
    content_type: str,
    expires_in: int = 3600,
    content_length: int | None = None,
) -> str:
    """Generate a presigned PUT URL to upload a private document.

    When *content_length* is given it is signed too, so R2 rejects a body of a different size.
    """
    client = _get_client()
    params = {
        "Bucket": R2.DOCUMENTS_BUCKET,
        "Key": f"private/{key}",
        "ContentType": content_type,
    }
    if content_length is not None:
        params["ContentLength"] = content_length
    return client.generate_presigned_url("put_object", Params=params, ExpiresIn=expires_in)


def head_document(key: str) -> StoredObject | None:
    """Return the size, content type and ETag of a private document, or ``None`` when it does not exist."""
    return _head_object(R2.DOCUMENTS_BUCKET, f"private/{key}")


def head_image(key: str) -> StoredObject | None:
    """Return the size, content type and ETag of a public image, or ``None`` when it does not exist."""
    return _head_object(R2.IMAGES_BUCKET, key)


def _head_object(bucket: str, key: str) -> StoredObject | None:
    client = _get_client()
    try:
        response = client.head_object(Bucket=bucket, Key=key)
    except ClientError as ex:
        if ex.response.get("Error", {}).get("Code") in _NOT_FOUND_CODES:
            return None
        raise
    return StoredObject(
        size=response["ContentLength"],
        content_type=response.get("ContentType"),
        etag=response.get("ETag"),
    )


def download_document(key: str) -> DownloadedDocument:
    """Return the content and the ETag of a private document."""
    client = _get_client()
    response = client.get_object(Bucket=R2.DOCUMENTS_BUCKET, Key=f"private/{key}")
    return DownloadedDocument(data=response["Body"].read(), etag=response.get("ETag"))


def copy_document(src: str, dst: str, if_match: str | None = None) -> None:
    """Copy a private document to another key of the documents bucket, only if its ETag is *if_match* when given."""
    client = _get_client()
    extra = {"CopySourceIfMatch": if_match} if if_match else {}
    client.copy_object(
        Bucket=R2.DOCUMENTS_BUCKET,
        Key=f"private/{dst}",
        CopySource={"Bucket": R2.DOCUMENTS_BUCKET, "Key": f"private/{src}"},
        **extra,
    )


def is_not_found(ex: ClientError) -> bool:
    """Return whether a storage error means the object does not exist."""
    return ex.response.get("Error", {}).get("Code") in _NOT_FOUND_CODES


def is_precondition_failed(ex: ClientError) -> bool:
    """Return whether *ex* is a failed conditional request (``412 PreconditionFailed``)."""
    error = ex.response.get("Error", {})
    status = ex.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return error.get("Code") in {"PreconditionFailed", "412"} or status == 412


def delete_document(key: str) -> None:
    """Permanently delete a private document (temporary files; final documents use ``soft_delete_document``)."""
    client = _get_client()
    client.delete_object(Bucket=R2.DOCUMENTS_BUCKET, Key=f"private/{key}")


def delete_documents_best_effort(keys: list[str]) -> int:
    """Permanently delete each document, logging failures instead of raising; return how many were deleted."""
    deleted = 0
    for key in keys:
        try:
            delete_document(key)
        except Exception as ex:  # noqa: BLE001, RUF100
            logger.error("Storage delete failed for '%s': %s", key, ex, exc_info=True)
        else:
            deleted += 1
    return deleted


def generate_document_read_url(key: str, expires_in: int = 3600) -> str:
    """Generate a presigned GET URL to temporarily read a private document."""
    client = _get_client()
    return client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": R2.DOCUMENTS_BUCKET,
            "Key": f"private/{key}",
        },
        ExpiresIn=expires_in,
    )


def generate_image_upload_url(
    key: str,
    content_type: str,
    expires_in: int = 3600,
    content_length: int | None = None,
) -> str:
    """Generate a presigned PUT URL to upload an image to the public bucket.

    When *content_length* is given it is signed too, so R2 rejects a body of a different size.
    """
    client = _get_client()
    params = {
        "Bucket": R2.IMAGES_BUCKET,
        "Key": key,
        "ContentType": content_type,
    }
    if content_length is not None:
        params["ContentLength"] = content_length
    return client.generate_presigned_url("put_object", Params=params, ExpiresIn=expires_in)


def image_key_from_url(url: str) -> str | None:
    """Return the key of a public image URL of our bucket, or ``None`` when the URL is not ours."""
    prefix = f"{R2.PUBLIC_URL.rstrip('/')}/"
    if not R2.PUBLIC_URL or not url.startswith(prefix):
        return None
    return url[len(prefix) :]


def delete_image(key: str) -> None:
    """Permanently delete a public image that was never attached (rejected uploads)."""
    client = _get_client()
    client.delete_object(Bucket=R2.IMAGES_BUCKET, Key=key)


def get_image_public_url(key: str) -> str:
    """Return the public URL for an image stored in the public bucket."""
    return f"{R2.PUBLIC_URL.rstrip('/')}/{key}"


def upload_image(key: str, data: bytes, content_type: str) -> str:
    """Upload an image to the public bucket and return its public URL."""
    client = _get_client()
    client.put_object(
        Bucket=R2.IMAGES_BUCKET,
        Key=key,
        Body=data,
        ContentType=content_type,
    )
    return get_image_public_url(key)


def soft_delete_object(bucket: str, key: str) -> None:
    """Move an object to the `deleted/` prefix of its bucket instead of removing it."""
    client = _get_client()
    client.copy_object(
        Bucket=bucket,
        Key=f"deleted/{key}",
        CopySource={"Bucket": bucket, "Key": key},
    )
    client.delete_object(Bucket=bucket, Key=key)


def soft_delete_document(key: str) -> None:
    """Move a private document (stored under `private/<key>`) to the `deleted/` prefix."""
    soft_delete_object(R2.DOCUMENTS_BUCKET, f"private/{key}")


def soft_delete_documents_best_effort(keys: list[str]) -> None:
    """Move each document to the `deleted/` prefix, logging failures instead of raising."""
    for key in keys:
        try:
            soft_delete_document(key)
        except Exception as ex:  # noqa: BLE001, RUF100
            logger.error("Storage cleanup failed for '%s': %s", key, ex, exc_info=True)


def soft_delete_image(url: str) -> bool:
    """Move a public image to the `deleted/` prefix. Return False if the URL is not from our bucket."""
    prefix = f"{R2.PUBLIC_URL.rstrip('/')}/"
    if not url.startswith(prefix):
        return False
    soft_delete_object(R2.IMAGES_BUCKET, url[len(prefix) :])
    return True
