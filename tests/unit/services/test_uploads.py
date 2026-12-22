from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.config import UPLOADS
from app.errors.document_analysis import EmptyFileException, FileTooLargeException
from app.errors.upload import (
    DocumentKeyInUseException,
    InvalidUploadReferenceException,
    StorageUnavailableException,
    UploadedFileMismatchException,
    UploadedFileMissingException,
)
from app.services import uploads
from app.services.uploads import check_declared_size, verify_document_upload, verify_image_upload, verify_new_images
from app.storage.r2 import StoredObject

FILE_UUID = "0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b"
PUBLIC_URL = "https://pub.example.com"
DOC_KEY = f"car/CAR-1/{FILE_UUID}.pdf"
IMAGE_URL = f"{PUBLIC_URL}/car_photo/CAR-1/{FILE_UUID}.jpg"


def _not_used(_key):
    return False


@pytest.fixture
def storage(monkeypatch):
    mock = MagicMock()
    mock.head_document.return_value = StoredObject(size=1024, content_type="application/pdf")
    mock.head_image.return_value = StoredObject(size=1024, content_type="image/jpeg")
    mock.image_key_from_url.side_effect = lambda url: url[len(PUBLIC_URL) + 1 :] if url.startswith(f"{PUBLIC_URL}/") else None
    monkeypatch.setattr(uploads, "r2", mock)
    monkeypatch.setattr(UPLOADS, "MAX_DOCUMENT_BYTES", 15 * 1024 * 1024)
    monkeypatch.setattr(UPLOADS, "MAX_IMAGE_BYTES", 10 * 1024 * 1024)
    return mock


class TestCheckDeclaredSize:
    """Declared sizes before signing."""

    @pytest.mark.parametrize("size", [1, 100])
    def test_accepts_sizes_up_to_the_limit(self, size):
        check_declared_size(size, 100)

    @pytest.mark.parametrize("size", [0, -1])
    def test_rejects_empty(self, size):
        with pytest.raises(EmptyFileException) as exc:
            check_declared_size(size, 100)

        assert exc.value.detail == "The file is empty"

    def test_rejects_over_the_limit_with_max_bytes(self):
        with pytest.raises(FileTooLargeException) as exc:
            check_declared_size(101, 100)

        assert exc.value.extra == {"max_bytes": 100}
        assert exc.value.detail.startswith("The file exceeds")

    def test_keeps_the_file_index(self):
        with pytest.raises(FileTooLargeException, match="File 2 exceeds"):
            check_declared_size(101, 100, index=2)


class TestVerifyDocumentUpload:
    """Stored documents checked on confirmation."""

    def test_valid_document(self, storage):
        verify_document_upload(DOC_KEY, "car", "CAR-1", _not_used)

        storage.head_document.assert_called_once_with(DOC_KEY)
        storage.delete_document.assert_not_called()

    @pytest.mark.parametrize(
        "key",
        [
            f"car/OTHER/{FILE_UUID}.pdf",
            f"driver/CAR-1/{FILE_UUID}.pdf",
            f"tmp/analysis/{FILE_UUID}/0.pdf",
            f"car/CAR-1/{FILE_UUID}.exe",
            "car/CAR-1/not-a-uuid.pdf",
            f"car/CAR-1/sub/{FILE_UUID}.pdf",
            f"../car/CAR-1/{FILE_UUID}.pdf",
        ],
    )
    def test_rejects_keys_not_issued_for_the_entity_without_touching_storage(self, storage, key):
        with pytest.raises(InvalidUploadReferenceException):
            verify_document_upload(key, "car", "CAR-1", _not_used)

        storage.head_document.assert_not_called()
        storage.delete_document.assert_not_called()

    def test_rejects_a_key_already_used_without_touching_storage(self, storage):
        with pytest.raises(DocumentKeyInUseException):
            verify_document_upload(DOC_KEY, "car", "CAR-1", lambda _key: True)

        storage.head_document.assert_not_called()
        storage.delete_document.assert_not_called()

    def test_checks_the_owner_before_the_key_use(self, storage):
        with pytest.raises(InvalidUploadReferenceException):
            verify_document_upload(DOC_KEY, "car", "OTHER", lambda _key: True)

        storage.head_document.assert_not_called()

    def test_missing_file(self, storage):
        storage.head_document.return_value = None

        with pytest.raises(UploadedFileMissingException):
            verify_document_upload(DOC_KEY, "car", "CAR-1", _not_used)

        storage.delete_document.assert_not_called()

    @pytest.mark.parametrize(
        ("stored", "error"),
        [
            (StoredObject(size=0, content_type="application/pdf"), EmptyFileException),
            (StoredObject(size=15 * 1024 * 1024 + 1, content_type="application/pdf"), FileTooLargeException),
            (StoredObject(size=10, content_type="application/zip"), UploadedFileMismatchException),
            (StoredObject(size=10, content_type="image/png"), UploadedFileMismatchException),
            (StoredObject(size=10, content_type=None), UploadedFileMismatchException),
        ],
    )
    def test_invalid_file_is_deleted(self, storage, stored, error):
        storage.head_document.return_value = stored

        with pytest.raises(error):
            verify_document_upload(DOC_KEY, "car", "CAR-1", _not_used)

        storage.delete_document.assert_called_once_with(DOC_KEY)

    @pytest.mark.parametrize(
        "failure",
        [ClientError({"Error": {"Code": "500"}}, "DeleteObject"), EndpointConnectionError(endpoint_url="https://r2")],
    )
    def test_failed_delete_still_rejects(self, storage, failure):
        storage.head_document.return_value = StoredObject(size=0, content_type="application/pdf")
        storage.delete_document.side_effect = failure

        with pytest.raises(EmptyFileException):
            verify_document_upload(DOC_KEY, "car", "CAR-1", _not_used)

    @pytest.mark.parametrize(
        "failure",
        [ClientError({"Error": {"Code": "500"}}, "HeadObject"), EndpointConnectionError(endpoint_url="https://r2")],
    )
    def test_storage_failure_on_the_check_is_unavailable(self, storage, failure):
        storage.head_document.side_effect = failure

        with pytest.raises(StorageUnavailableException) as exc:
            verify_document_upload(DOC_KEY, "car", "CAR-1", _not_used)

        assert exc.value.status_code == 503
        assert exc.value.code == "storage_unavailable"
        storage.delete_document.assert_not_called()


class TestVerifyImageUpload:
    """Stored images checked when attached."""

    def test_valid_image(self, storage):
        verify_image_upload(IMAGE_URL, "car_photo", "CAR-1")

        storage.head_image.assert_called_once_with(f"car_photo/CAR-1/{FILE_UUID}.jpg")

    @pytest.mark.parametrize(
        "url",
        [
            f"https://evil.example.com/car_photo/CAR-1/{FILE_UUID}.jpg",
            f"{PUBLIC_URL}/car_photo/OTHER/{FILE_UUID}.jpg",
            f"{PUBLIC_URL}/car_agency_image/CAR-1/{FILE_UUID}.jpg",
            f"{PUBLIC_URL}/car_photo/CAR-1/{FILE_UUID}.pdf",
        ],
    )
    def test_rejects_urls_not_issued_for_the_entity(self, storage, url):
        with pytest.raises(InvalidUploadReferenceException):
            verify_image_upload(url, "car_photo", "CAR-1")

        storage.head_image.assert_not_called()

    def test_uses_the_image_limit(self, storage):
        storage.head_image.return_value = StoredObject(size=10 * 1024 * 1024 + 1, content_type="image/jpeg")

        with pytest.raises(FileTooLargeException) as exc:
            verify_image_upload(IMAGE_URL, "car_photo", "CAR-1")

        assert exc.value.extra == {"max_bytes": 10 * 1024 * 1024}
        storage.delete_image.assert_called_once_with(f"car_photo/CAR-1/{FILE_UUID}.jpg")

    def test_rejects_a_pdf_stored_as_image(self, storage):
        storage.head_image.return_value = StoredObject(size=10, content_type="application/pdf")

        with pytest.raises(UploadedFileMismatchException):
            verify_image_upload(IMAGE_URL, "car_photo", "CAR-1")

        storage.delete_image.assert_called_once()

    def test_storage_failure_on_the_check_is_unavailable(self, storage):
        storage.head_image.side_effect = EndpointConnectionError(endpoint_url="https://r2")

        with pytest.raises(StorageUnavailableException):
            verify_image_upload(IMAGE_URL, "car_photo", "CAR-1")

        storage.delete_image.assert_not_called()

    def test_missing_image(self, storage):
        storage.head_image.return_value = None

        with pytest.raises(UploadedFileMissingException):
            verify_image_upload(IMAGE_URL, "car_photo", "CAR-1")


class TestVerifyNewImages:
    """Only URLs the entity does not reference yet are checked."""

    def test_skips_known_and_empty_urls(self, storage):
        verify_new_images([None, "https://legacy.example/a.jpg"], ["https://legacy.example/a.jpg"], "car_photo", "CAR-1")

        storage.head_image.assert_not_called()

    @pytest.mark.usefixtures("storage")
    def test_checks_new_urls(self):
        with pytest.raises(InvalidUploadReferenceException):
            verify_new_images(["https://legacy.example/b.jpg"], ["https://legacy.example/a.jpg"], "car_photo", "CAR-1")
