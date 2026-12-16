import re
from collections.abc import Callable, Iterable

from botocore.exceptions import BotoCoreError, ClientError

from app.config import UPLOADS
from app.errors import PegazzoException
from app.errors.document_analysis import EmptyFileException, FileTooLargeException
from app.errors.upload import (
    DocumentKeyInUseException,
    InvalidUploadReferenceException,
    StorageUnavailableException,
    UploadedFileMismatchException,
    UploadedFileMissingException,
)
from app.schemas.document import ALLOWED_CONTENT_TYPES, extension_for
from app.schemas.image import ALLOWED_IMAGE_CONTENT_TYPES
from app.storage import r2
from app.storage.r2 import StoredObject
from app.utils.logging_config import logger

_UUID_PATTERN = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_DOCUMENT_EXTENSIONS = frozenset(extension_for(content_type) for content_type in ALLOWED_CONTENT_TYPES)
_IMAGE_EXTENSIONS = frozenset(extension_for(content_type) for content_type in ALLOWED_IMAGE_CONTENT_TYPES)


def check_declared_size(size: int, max_bytes: int, index: int | None = None) -> None:
    """Reject a declared file size that is empty or over *max_bytes*."""
    if size <= 0:
        raise EmptyFileException(index)
    if size > max_bytes:
        raise FileTooLargeException(index, max_bytes)


def verify_document_upload(key: str, entity_type: str, entity_id: str, key_in_use: Callable[[str], bool]) -> None:
    """Check that *key* was issued for the entity, is not used yet and its stored file is valid; delete an invalid file."""
    extension = _own_key_extension(key, entity_type, entity_id, _DOCUMENT_EXTENSIONS)
    if extension is None:
        raise InvalidUploadReferenceException
    if key_in_use(key):
        raise DocumentKeyInUseException
    _verify_stored(
        _head(r2.head_document, key),
        extension,
        ALLOWED_CONTENT_TYPES,
        UPLOADS.MAX_DOCUMENT_BYTES,
        lambda: r2.delete_document(key),
    )


def verify_image_upload(url: str, entity_type: str, entity_id: str) -> None:
    """Check that *url* was issued for the entity and its stored image is valid; delete the image when it is not."""
    key = r2.image_key_from_url(url)
    extension = _own_key_extension(key, entity_type, entity_id, _IMAGE_EXTENSIONS) if key else None
    if extension is None:
        raise InvalidUploadReferenceException
    _verify_stored(
        _head(r2.head_image, key),
        extension,
        ALLOWED_IMAGE_CONTENT_TYPES,
        UPLOADS.MAX_IMAGE_BYTES,
        lambda: r2.delete_image(key),
    )


def verify_new_images(urls: Iterable[str | None], current: Iterable[str | None], entity_type: str, entity_id: str) -> None:
    """Verify each image URL that the entity does not reference yet (URLs it already has are kept as they are)."""
    known = {url for url in current if url}
    for url in urls:
        if url and url not in known:
            verify_image_upload(url, entity_type, entity_id)


def _head(head: Callable[[str], StoredObject | None], key: str) -> StoredObject | None:
    try:
        return head(key)
    except (BotoCoreError, ClientError) as ex:
        logger.error("Storage check of an uploaded file failed: %s", ex, exc_info=True)
        raise StorageUnavailableException from ex


def _own_key_extension(key: str, entity_type: str, entity_id: str, extensions: frozenset[str]) -> str | None:
    pattern = rf"{re.escape(entity_type)}/{re.escape(entity_id)}/{_UUID_PATTERN}\.([a-z]+)"
    match = re.fullmatch(pattern, key)
    if match is None or match.group(1) not in extensions:
        return None
    return match.group(1)


def _stored_file_error(
    stored: StoredObject,
    extension: str,
    allowed_types: frozenset[str],
    max_bytes: int,
) -> PegazzoException | None:
    if stored.size <= 0:
        return EmptyFileException()
    if stored.size > max_bytes:
        return FileTooLargeException(None, max_bytes)
    if stored.content_type not in allowed_types or extension_for(stored.content_type) != extension:
        return UploadedFileMismatchException()
    return None


def _verify_stored(
    stored: StoredObject | None,
    extension: str,
    allowed_types: frozenset[str],
    max_bytes: int,
    delete: Callable[[], None],
) -> None:
    if stored is None:
        raise UploadedFileMissingException
    error = _stored_file_error(stored, extension, allowed_types, max_bytes)
    if error is None:
        return
    try:
        delete()
    except (BotoCoreError, ClientError) as ex:
        logger.error("Storage delete of a rejected upload failed: %s", ex, exc_info=True)
    raise error
