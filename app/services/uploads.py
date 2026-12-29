import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from app.config import UPLOADS
from app.enum.crm import ImageEntityType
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


@dataclass(frozen=True)
class ImageOwner:
    """The image fields and storage folders of one kind of entity (a car or a driver)."""

    label: str
    folders: tuple[ImageEntityType, ...]
    urls: Callable[[Any], list[str | None]]

    def release(
        self,
        entity_id: str,
        before: Iterable[str | None],
        after: Iterable[str | None],
        in_use: Callable[[str], bool],
    ) -> None:
        """Move to `deleted/` the images in *before* that are not in *after*, after the change is committed (best effort).

        Only files under the entity's own folders are moved, and only when no car or driver (soft-deleted ones
        included) still references them. Failures are logged and never fail the request.
        """
        kept = {url for url in after if url}
        prefixes = tuple(r2.get_image_public_url(f"{folder}/{entity_id}/") for folder in self.folders)
        for url in dict.fromkeys(url for url in before if url and url not in kept):
            if not url.startswith(prefixes):
                logger.warning("Skipping an image of %s '%s': it is not stored under its own folder", self.label, entity_id)
                continue
            try:
                if in_use(url):
                    logger.info("Keeping an image of %s '%s': another record still references it", self.label, entity_id)
                    continue
                r2.soft_delete_image(url)
            except Exception as ex:  # noqa: BLE001, RUF100
                logger.error("Storage cleanup failed for an image of %s '%s': %s", self.label, entity_id, ex, exc_info=True)


CAR_IMAGES = ImageOwner(
    "car",
    (ImageEntityType.CAR_AGENCY_IMAGE, ImageEntityType.CAR_PHOTO),
    lambda car: [car.agency_image, *(car.photos or [])],
)
DRIVER_IMAGES = ImageOwner("driver", (ImageEntityType.DRIVER_PHOTO,), lambda driver: [driver.photo])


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
