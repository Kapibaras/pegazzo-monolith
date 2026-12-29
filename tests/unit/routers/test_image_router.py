import logging
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from app.config import UPLOADS
from app.errors.database import DBOperationError
from app.storage.r2 import StoredObject

PRESIGNED_PUT_URL = "https://r2.example.com/image-presigned-put"
PUBLIC_URL = "https://pub.example.com/car_photo/CAR001/some-uuid.jpg"
FILE_UUID = "0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b"
AGENCY_URL = f"https://pub.example.com/car_agency_image/CAR001/{FILE_UUID}.jpg"
PHOTO_URL = f"https://pub.example.com/car_photo/CAR001/{FILE_UUID}.jpg"
DRIVER_PHOTO_URL = f"https://pub.example.com/driver_photo/DRV001/{FILE_UUID}.jpg"

CAR_ID = "CAR001"
DRIVER_ID = "DRV001"


@pytest.mark.usefixtures("authorized_client", "client", "stored_uploads")
class TestImageRouter:
    """Tests for the image management endpoints."""

    # -------------------------------------------------------------------------
    # POST /management/images/upload-url
    # -------------------------------------------------------------------------

    def test_request_upload_url_car_photo(self, authorized_client):
        with (
            patch("app.services.image.r2.generate_image_upload_url", return_value=PRESIGNED_PUT_URL),
            patch("app.services.image.r2.get_image_public_url", return_value=PUBLIC_URL),
        ):
            response = authorized_client.post(
                "/pegazzo/management/images/upload-url",
                json={
                    "filename": "photo.jpg",
                    "size": 1024,
                    "content_type": "image/jpeg",
                    "entity_type": "car_photo",
                    "entity_id": CAR_ID,
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["upload_url"] == PRESIGNED_PUT_URL
        assert data["public_url"] == PUBLIC_URL
        assert data["key"].startswith("car_photo/CAR001/")
        assert data["key"].endswith(".jpg")
        assert data["expires_in"] == 3600

    def test_request_upload_url_car_agency_image(self, authorized_client):
        with (
            patch("app.services.image.r2.generate_image_upload_url", return_value=PRESIGNED_PUT_URL),
            patch("app.services.image.r2.get_image_public_url", return_value=PUBLIC_URL),
        ):
            response = authorized_client.post(
                "/pegazzo/management/images/upload-url",
                json={
                    "filename": "agency.png",
                    "size": 1024,
                    "content_type": "image/png",
                    "entity_type": "car_agency_image",
                    "entity_id": CAR_ID,
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["key"].startswith("car_agency_image/CAR001/")
        assert data["key"].endswith(".png")

    def test_request_upload_url_driver_photo(self, authorized_client):
        with (
            patch("app.services.image.r2.generate_image_upload_url", return_value=PRESIGNED_PUT_URL),
            patch("app.services.image.r2.get_image_public_url", return_value=PUBLIC_URL),
        ):
            response = authorized_client.post(
                "/pegazzo/management/images/upload-url",
                json={
                    "filename": "driver.webp",
                    "size": 1024,
                    "content_type": "image/webp",
                    "entity_type": "driver_photo",
                    "entity_id": DRIVER_ID,
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["key"].startswith("driver_photo/DRV001/")
        assert data["key"].endswith(".webp")

    def test_request_upload_url_invalid_content_type(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/images/upload-url",
            json={
                "filename": "file.gif",
                "size": 1024,
                "content_type": "image/gif",
                "entity_type": "car_photo",
                "entity_id": CAR_ID,
            },
        )
        assert response.status_code == 400
        assert "not allowed" in response.json()["detail"]
        assert response.json()["code"] == "unsupported_content_type"

    def test_request_upload_url_car_not_found(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/images/upload-url",
            json={
                "filename": "photo.jpg",
                "size": 1024,
                "content_type": "image/jpeg",
                "entity_type": "car_photo",
                "entity_id": "NONEXISTENT",
            },
        )
        assert response.status_code == 404
        assert "car" in response.json()["detail"].lower()

    def test_request_upload_url_driver_not_found(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/images/upload-url",
            json={
                "filename": "photo.jpg",
                "size": 1024,
                "content_type": "image/jpeg",
                "entity_type": "driver_photo",
                "entity_id": "NONEXISTENT",
            },
        )
        assert response.status_code == 404
        assert "driver" in response.json()["detail"].lower()

    def test_request_upload_url_soft_deleted_driver(self, authorized_client):
        authorized_client.image_repo.drivers[0].deleted_at = datetime.now(UTC)
        response = authorized_client.post(
            "/pegazzo/management/images/upload-url",
            json={
                "filename": "photo.jpg",
                "size": 1024,
                "content_type": "image/jpeg",
                "entity_type": "driver_photo",
                "entity_id": DRIVER_ID,
            },
        )
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # PATCH /management/images/cars/{car_id}/agency-image
    # -------------------------------------------------------------------------

    def test_set_car_agency_image(self, authorized_client):
        response = authorized_client.patch(
            f"/pegazzo/management/images/cars/{CAR_ID}/agency-image",
            json={"url": AGENCY_URL},
        )
        assert response.status_code == 200
        assert "agency image" in response.json()["message"].lower()
        assert authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image == AGENCY_URL

    def test_set_car_agency_image_car_not_found(self, authorized_client):
        response = authorized_client.patch(
            "/pegazzo/management/images/cars/NOPE/agency-image",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # POST /management/images/cars/{car_id}/photos
    # -------------------------------------------------------------------------

    def test_add_car_photo(self, authorized_client):
        response = authorized_client.post(
            f"/pegazzo/management/images/cars/{CAR_ID}/photos",
            json={"url": PHOTO_URL},
        )
        assert response.status_code == 201
        assert "photo added" in response.json()["message"].lower()
        assert PHOTO_URL in authorized_client.image_repo.get_car_by_id(CAR_ID).photos

    def test_add_car_photo_max_exceeded(self, authorized_client):
        car = authorized_client.image_repo.get_car_by_id(CAR_ID)
        car.photos = ["url1.jpg", "url2.jpg", "url3.jpg", "url4.jpg"]

        response = authorized_client.post(
            f"/pegazzo/management/images/cars/{CAR_ID}/photos",
            json={"url": "url5.jpg"},
        )
        assert response.status_code == 400
        assert "4" in response.json()["detail"]

    def test_add_car_photo_car_not_found(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/images/cars/NOPE/photos",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # DELETE /management/images/cars/{car_id}/photos
    # -------------------------------------------------------------------------

    def test_remove_car_photo(self, authorized_client):
        car = authorized_client.image_repo.get_car_by_id(CAR_ID)
        car.photos = ["car_photo/CAR001/to-remove.jpg"]

        response = authorized_client.request(
            "DELETE",
            f"/pegazzo/management/images/cars/{CAR_ID}/photos",
            json={"url": "car_photo/CAR001/to-remove.jpg"},
        )
        assert response.status_code == 200
        assert "car_photo/CAR001/to-remove.jpg" not in authorized_client.image_repo.get_car_by_id(CAR_ID).photos

    def test_remove_car_photo_not_found(self, authorized_client):
        response = authorized_client.request(
            "DELETE",
            f"/pegazzo/management/images/cars/{CAR_ID}/photos",
            json={"url": "nonexistent.jpg"},
        )
        assert response.status_code == 404

    def test_remove_car_photo_car_not_found(self, authorized_client):
        response = authorized_client.request(
            "DELETE",
            "/pegazzo/management/images/cars/NOPE/photos",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # Soft-deleted cars are not reachable through the image endpoints
    # -------------------------------------------------------------------------

    @staticmethod
    def _soft_delete_car(authorized_client):
        authorized_client.image_repo.cars[0].deleted_at = datetime.now(UTC)

    def test_set_car_agency_image_soft_deleted_car(self, authorized_client):
        self._soft_delete_car(authorized_client)
        response = authorized_client.patch(
            f"/pegazzo/management/images/cars/{CAR_ID}/agency-image",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    def test_add_car_photo_soft_deleted_car(self, authorized_client):
        self._soft_delete_car(authorized_client)
        response = authorized_client.post(
            f"/pegazzo/management/images/cars/{CAR_ID}/photos",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    def test_remove_car_photo_soft_deleted_car(self, authorized_client):
        self._soft_delete_car(authorized_client)
        response = authorized_client.request(
            "DELETE",
            f"/pegazzo/management/images/cars/{CAR_ID}/photos",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # PATCH /management/images/drivers/{driver_id}/photo
    # -------------------------------------------------------------------------

    def test_set_driver_photo(self, authorized_client):
        response = authorized_client.patch(
            f"/pegazzo/management/images/drivers/{DRIVER_ID}/photo",
            json={"url": DRIVER_PHOTO_URL},
        )
        assert response.status_code == 200
        assert "photo" in response.json()["message"].lower()
        assert authorized_client.image_repo.get_driver_by_id(DRIVER_ID).photo == DRIVER_PHOTO_URL

    def test_set_driver_photo_driver_not_found(self, authorized_client):
        response = authorized_client.patch(
            "/pegazzo/management/images/drivers/NOPE/photo",
            json={"url": "some/url.jpg"},
        )
        assert response.status_code == 404

    def test_set_driver_photo_soft_deleted_driver(self, authorized_client):
        authorized_client.image_repo.drivers[0].deleted_at = datetime.now(UTC)
        response = authorized_client.patch(
            f"/pegazzo/management/images/drivers/{DRIVER_ID}/photo",
            json={"url": DRIVER_PHOTO_URL},
        )
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # RBAC — unauthenticated
    # -------------------------------------------------------------------------

    @pytest.mark.parametrize(
        ("method", "endpoint", "body"),
        [
            (
                "post",
                "/pegazzo/management/images/upload-url",
                {"filename": "f.jpg", "content_type": "image/jpeg", "entity_type": "car_photo", "entity_id": "X"},
            ),
            ("patch", f"/pegazzo/management/images/cars/{CAR_ID}/agency-image", {"url": "u"}),
            ("post", f"/pegazzo/management/images/cars/{CAR_ID}/photos", {"url": "u"}),
            ("DELETE", f"/pegazzo/management/images/cars/{CAR_ID}/photos", {"url": "u"}),
            ("patch", f"/pegazzo/management/images/drivers/{DRIVER_ID}/photo", {"url": "u"}),
        ],
    )
    def test_protected_routes_require_auth(self, method, endpoint, body, client):
        if method == "DELETE":
            response = client.request("DELETE", endpoint, json=body)
        else:
            func = getattr(client, method)
            response = func(endpoint, json=body)
        assert response.status_code == 401


def _image_upload_body(**overrides):
    return {
        "filename": "photo.jpg",
        "content_type": "image/jpeg",
        "size": 1024,
        "entity_type": "car_photo",
        "entity_id": CAR_ID,
    } | overrides


@pytest.mark.usefixtures("authorized_client")
class TestImageUploadLimits:
    """Size limits before signing and checks of the stored image when it is attached."""

    def test_signs_the_declared_size(self, authorized_client):
        with (
            patch("app.services.image.r2.generate_image_upload_url", return_value=PRESIGNED_PUT_URL) as signer,
            patch("app.services.image.r2.get_image_public_url", return_value=PUBLIC_URL),
        ):
            response = authorized_client.post("/pegazzo/management/images/upload-url", json=_image_upload_body(size=2048))

        assert response.status_code == 200
        assert signer.call_args.kwargs["content_length"] == 2048

    def test_size_is_required(self, authorized_client):
        body = _image_upload_body()
        del body["size"]

        response = authorized_client.post("/pegazzo/management/images/upload-url", json=body)

        assert response.status_code == 422

    def test_empty_image(self, authorized_client):
        response = authorized_client.post("/pegazzo/management/images/upload-url", json=_image_upload_body(size=0))

        assert response.status_code == 400
        assert response.json()["code"] == "empty_file"

    def test_image_over_the_image_limit(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/images/upload-url",
            json=_image_upload_body(size=UPLOADS.MAX_IMAGE_BYTES + 1),
        )

        assert response.status_code == 400
        assert response.json()["code"] == "file_too_large"
        assert response.json()["max_bytes"] == UPLOADS.MAX_IMAGE_BYTES

    @pytest.mark.usefixtures("stored_uploads")
    @pytest.mark.parametrize(
        ("method", "path", "url"),
        [
            ("patch", f"cars/{CAR_ID}/agency-image", "https://evil.example.com/a.jpg"),
            ("patch", f"cars/{CAR_ID}/agency-image", PHOTO_URL),
            ("post", f"cars/{CAR_ID}/photos", AGENCY_URL),
            ("patch", f"drivers/{DRIVER_ID}/photo", PHOTO_URL),
        ],
    )
    def test_attach_rejects_urls_not_issued_for_the_entity(self, authorized_client, method, path, url):
        response = getattr(authorized_client, method)(f"/pegazzo/management/images/{path}", json={"url": url})

        assert response.status_code == 400
        assert response.json()["code"] == "invalid_upload_reference"

    def test_attach_rejects_a_missing_image(self, authorized_client, stored_uploads):
        stored_uploads.head_image.return_value = None

        response = authorized_client.post(f"/pegazzo/management/images/cars/{CAR_ID}/photos", json={"url": PHOTO_URL})

        assert response.status_code == 400
        assert response.json()["code"] == "uploaded_file_missing"
        assert authorized_client.image_repo.get_car_by_id(CAR_ID).photos == []

    def test_attach_deletes_an_oversized_image(self, authorized_client, stored_uploads):
        stored_uploads.head_image.return_value = StoredObject(size=UPLOADS.MAX_IMAGE_BYTES + 1, content_type="image/jpeg")

        response = authorized_client.patch(
            f"/pegazzo/management/images/drivers/{DRIVER_ID}/photo",
            json={"url": DRIVER_PHOTO_URL},
        )

        assert response.status_code == 400
        assert response.json()["code"] == "file_too_large"
        stored_uploads.delete_image.assert_called_once_with(f"driver_photo/{DRIVER_ID}/{FILE_UUID}.jpg")
        assert authorized_client.image_repo.get_driver_by_id(DRIVER_ID).photo is None

    def test_reattaching_the_current_image_skips_the_check(self, authorized_client, stored_uploads):
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = "https://legacy.example/a.jpg"

        response = authorized_client.patch(
            f"/pegazzo/management/images/cars/{CAR_ID}/agency-image",
            json={"url": "https://legacy.example/a.jpg"},
        )

        assert response.status_code == 200
        stored_uploads.head_image.assert_not_called()


OLD_UUID = "5d2e8f1a-3b4c-4d6e-8f9a-0b1c2d3e4f5a"
OLD_AGENCY_URL = f"https://pub.example.com/car_agency_image/CAR001/{OLD_UUID}.jpg"
OLD_PHOTO_URL = f"https://pub.example.com/car_photo/CAR001/{OLD_UUID}.jpg"
OLD_DRIVER_PHOTO_URL = f"https://pub.example.com/driver_photo/DRV001/{OLD_UUID}.jpg"


@pytest.mark.usefixtures("authorized_client", "stored_uploads")
class TestReleaseReplacedImages:
    """Replaced or removed images are moved to deleted/ after the change is saved."""

    def _replace_agency_image(self, authorized_client):
        return authorized_client.patch(f"/pegazzo/management/images/cars/{CAR_ID}/agency-image", json={"url": AGENCY_URL})

    def _remove_photo(self, authorized_client, url):
        return authorized_client.request("DELETE", f"/pegazzo/management/images/cars/{CAR_ID}/photos", json={"url": url})

    def test_replaced_agency_image_is_moved(self, authorized_client, stored_uploads):
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = OLD_AGENCY_URL

        response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_called_once_with(OLD_AGENCY_URL)

    def test_reattaching_the_same_agency_image_moves_nothing(self, authorized_client, stored_uploads):
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = AGENCY_URL

        response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    def test_first_agency_image_moves_nothing(self, authorized_client, stored_uploads):
        response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    def test_removed_photo_is_moved(self, authorized_client, stored_uploads):
        authorized_client.image_repo.get_car_by_id(CAR_ID).photos = [OLD_PHOTO_URL, PHOTO_URL]

        response = self._remove_photo(authorized_client, OLD_PHOTO_URL)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_called_once_with(OLD_PHOTO_URL)

    def test_removed_photo_still_used_by_the_car_is_kept(self, authorized_client, stored_uploads):
        car = authorized_client.image_repo.get_car_by_id(CAR_ID)
        car.photos = [OLD_AGENCY_URL]
        car.agency_image = OLD_AGENCY_URL

        response = self._remove_photo(authorized_client, OLD_AGENCY_URL)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    def test_image_referenced_by_another_record_is_kept(self, authorized_client, stored_uploads):
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = OLD_AGENCY_URL
        authorized_client.image_repo.referenced_urls.add(OLD_AGENCY_URL)

        response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    def test_image_outside_the_own_folder_is_kept(self, authorized_client, stored_uploads, caplog):
        foreign = f"https://pub.example.com/car_agency_image/CAR999/{OLD_UUID}.jpg"
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = foreign

        with caplog.at_level(logging.WARNING):
            response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()
        assert "Skipping an image of car 'CAR001'" in caplog.text
        assert foreign not in caplog.text

    def test_storage_failure_does_not_fail_the_request(self, authorized_client, stored_uploads, caplog):
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = OLD_AGENCY_URL
        stored_uploads.soft_delete_image.side_effect = RuntimeError("R2 down")

        with caplog.at_level(logging.ERROR):
            response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        assert authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image == AGENCY_URL
        assert "Storage cleanup failed for an image of car 'CAR001'" in caplog.text

    def test_reference_check_failure_does_not_fail_the_request(self, authorized_client, stored_uploads, monkeypatch):
        authorized_client.image_repo.get_car_by_id(CAR_ID).agency_image = OLD_AGENCY_URL
        monkeypatch.setattr(authorized_client.image_repo, "image_in_use", MagicMock(side_effect=RuntimeError("db down")))

        response = self._replace_agency_image(authorized_client)

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    def test_nothing_is_moved_when_the_save_fails(self, authorized_client, stored_uploads, monkeypatch):
        authorized_client.image_repo.get_driver_by_id(DRIVER_ID).photo = OLD_DRIVER_PHOTO_URL
        monkeypatch.setattr(
            authorized_client.image_repo,
            "set_driver_photo",
            MagicMock(side_effect=DBOperationError("Error updating driver photo")),
        )

        response = authorized_client.patch(
            f"/pegazzo/management/images/drivers/{DRIVER_ID}/photo",
            json={"url": DRIVER_PHOTO_URL},
        )

        assert response.status_code == 500
        stored_uploads.soft_delete_image.assert_not_called()

    def test_replaced_driver_photo_is_moved(self, authorized_client, stored_uploads):
        authorized_client.image_repo.get_driver_by_id(DRIVER_ID).photo = OLD_DRIVER_PHOTO_URL

        response = authorized_client.patch(
            f"/pegazzo/management/images/drivers/{DRIVER_ID}/photo",
            json={"url": DRIVER_PHOTO_URL},
        )

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_called_once_with(OLD_DRIVER_PHOTO_URL)
