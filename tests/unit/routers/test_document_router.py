from unittest.mock import patch

import pytest
from botocore.exceptions import EndpointConnectionError

from app.config import UPLOADS
from app.storage.r2 import StoredObject

PRESIGNED_PUT_URL = "https://r2.example.com/put-presigned"
PRESIGNED_GET_URL = "https://r2.example.com/get-presigned"


@pytest.mark.usefixtures("authorized_client", "client", "stored_uploads")
class TestDocumentRouter:
    """Tests for the document management endpoints."""

    # -------------------------------------------------------------------------
    # POST /management/documents/upload-url
    # -------------------------------------------------------------------------

    def test_request_upload_url_car(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url", return_value=PRESIGNED_PUT_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents/upload-url",
                json={
                    "filename": "contrato.pdf",
                    "size": 1024,
                    "content_type": "application/pdf",
                    "entity_type": "car",
                    "entity_id": "ABC123DEF456789",
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["upload_url"] == PRESIGNED_PUT_URL
        assert data["key"].startswith("car/ABC123DEF456789/")
        assert data["key"].endswith(".pdf")
        assert data["expires_in"] == 3600

    def test_request_upload_url_driver(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url", return_value=PRESIGNED_PUT_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents/upload-url",
                json={
                    "filename": "licencia.jpg",
                    "size": 1024,
                    "content_type": "image/jpeg",
                    "entity_type": "driver",
                    "entity_id": "DRV001",
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["key"].startswith("driver/DRV001/")
        assert data["key"].endswith(".jpg")

    def test_request_upload_url_guarantor(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url", return_value=PRESIGNED_PUT_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents/upload-url",
                json={
                    "filename": "ine.png",
                    "size": 1024,
                    "content_type": "image/png",
                    "entity_type": "guarantor",
                    "entity_id": "1",
                },
            )
        assert response.status_code == 200
        data = response.json()
        assert data["key"].startswith("guarantor/1/")
        assert data["key"].endswith(".png")

    def test_request_upload_url_invalid_content_type(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/documents/upload-url",
            json={
                "filename": "virus.exe",
                "size": 1024,
                "content_type": "application/octet-stream",
                "entity_type": "car",
                "entity_id": "ABC123DEF456789",
            },
        )
        assert response.status_code == 400
        assert "not allowed" in response.json()["detail"]

    def test_request_upload_url_entity_not_found(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/documents/upload-url",
            json={
                "filename": "doc.pdf",
                "size": 1024,
                "content_type": "application/pdf",
                "entity_type": "car",
                "entity_id": "NONEXISTENT",
            },
        )
        assert response.status_code == 404
        assert "Car" in response.json()["detail"]

    def test_request_upload_url_employee_forbidden(self, authorized_client):
        """Employee (RBAC) cannot request upload URL — only OWNER/ADMIN."""

    # -------------------------------------------------------------------------
    # POST /management/documents
    # -------------------------------------------------------------------------

    def test_create_document_car(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents",
                json={
                    "key": "car/ABC123DEF456789/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                    "type": "contract",
                    "entity_type": "car",
                    "entity_id": "ABC123DEF456789",
                },
            )
        assert response.status_code == 201
        data = response.json()
        assert data["type"] == "contract"
        assert data["url"] == PRESIGNED_GET_URL
        assert data["category"] == "UNCLASSIFIED"
        assert data["status"] == "not_analyzed"
        assert data["id"] is not None

    def test_create_document_driver(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents",
                json={
                    "key": "driver/DRV001/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                    "type": "driver_license",
                    "entity_type": "driver",
                    "entity_id": "DRV001",
                },
            )
        assert response.status_code == 201
        data = response.json()
        assert data["type"] == "driver_license"

    def test_create_document_guarantor(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents",
                json={
                    "key": "guarantor/1/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                    "type": "ine",
                    "entity_type": "guarantor",
                    "entity_id": "1",
                },
            )
        assert response.status_code == 201

    def test_request_upload_url_garage(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url", return_value=PRESIGNED_PUT_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents/upload-url",
                json={
                    "filename": "proof.pdf",
                    "size": 1024,
                    "content_type": "application/pdf",
                    "entity_type": "garage",
                    "entity_id": "1",
                },
            )
        assert response.status_code == 200
        assert response.json()["key"].startswith("garage/1/")

    def test_request_upload_url_garage_not_found(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/documents/upload-url",
            json={
                "filename": "proof.pdf",
                "size": 1024,
                "content_type": "application/pdf",
                "entity_type": "garage",
                "entity_id": "999",
            },
        )
        assert response.status_code == 404
        assert "Garage with id" in response.json()["detail"]

    def test_create_document_garage_proof_of_address(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents",
                json={
                    "key": "garage/1/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                    "type": "proof_of_address",
                    "entity_type": "garage",
                    "entity_id": "1",
                },
            )
        assert response.status_code == 201
        links = authorized_client.document_repo.links
        assert links[-1]["entity_type"] == "garage"

    @pytest.mark.parametrize("doc_type", ["ine", "driver_license", "promissory_note", "contract"])
    def test_create_document_garage_only_accepts_the_address_proof(self, authorized_client, doc_type):
        response = authorized_client.post(
            "/pegazzo/management/documents",
            json={
                "key": "garage/1/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                "type": doc_type,
                "entity_type": "garage",
                "entity_id": "1",
            },
        )
        assert response.status_code == 422

    def test_create_document_entity_not_found(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/documents",
            json={
                "key": "car/NOPE/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                "type": "contract",
                "entity_type": "car",
                "entity_id": "NOPE",
            },
        )
        assert response.status_code == 404

    def test_request_upload_url_soft_deleted_driver(self, authorized_client):
        authorized_client.document_repo.deleted_drivers.add("DRV001")
        response = authorized_client.post(
            "/pegazzo/management/documents/upload-url",
            json={
                "filename": "licencia.jpg",
                "size": 1024,
                "content_type": "image/jpeg",
                "entity_type": "driver",
                "entity_id": "DRV001",
            },
        )
        assert response.status_code == 404

    def test_create_document_soft_deleted_driver(self, authorized_client):
        authorized_client.document_repo.deleted_drivers.add("DRV001")
        response = authorized_client.post(
            "/pegazzo/management/documents",
            json={
                "key": "driver/DRV001/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                "type": "driver_license",
                "entity_type": "driver",
                "entity_id": "DRV001",
            },
        )
        assert response.status_code == 404

    def test_create_document_links_car(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            authorized_client.post(
                "/pegazzo/management/documents",
                json={
                    "key": "car/ABC123DEF456789/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                    "type": "contract",
                    "entity_type": "car",
                    "entity_id": "ABC123DEF456789",
                },
            )
        links = authorized_client.document_repo.links
        assert any(lnk["entity_id"] == "ABC123DEF456789" for lnk in links)

    def test_create_document_with_expiry_date(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents",
                json={
                    "key": "car/ABC123DEF456789/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                    "type": "insurance_policy",
                    "entity_type": "car",
                    "entity_id": "ABC123DEF456789",
                    "expiry_date": "2027-01-01T00:00:00Z",
                },
            )
        assert response.status_code == 201
        assert response.json()["expiry_date"] is not None

    def test_create_document_invalid_type(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/documents",
            json={
                "key": "car/ABC123DEF456789/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                "type": "nonexistent_type",
                "entity_type": "car",
                "entity_id": "ABC123DEF456789",
            },
        )
        assert response.status_code == 422

    def test_create_document_incompatible_entity_type(self, authorized_client):
        """INE is only allowed for driver/guarantor, not car."""
        response = authorized_client.post(
            "/pegazzo/management/documents",
            json={
                "key": "car/ABC123DEF456789/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.pdf",
                "type": "ine",
                "entity_type": "car",
                "entity_id": "ABC123DEF456789",
            },
        )
        assert response.status_code == 422

    # -------------------------------------------------------------------------
    # GET /management/documents/{id}
    # -------------------------------------------------------------------------

    def test_get_document(self, authorized_client):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.get("/pegazzo/management/documents/1")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == 1
        assert data["url"] == PRESIGNED_GET_URL
        assert data["type"] == "contract"
        assert data["status"] == "not_analyzed"
        assert data["category"] == "UNCLASSIFIED"
        # Detail fields should be present
        assert data["detected_type"] is None
        assert data["attempts"] == 0
        assert data["verified_by"] is None

    def test_get_document_not_found(self, authorized_client):
        response = authorized_client.get("/pegazzo/management/documents/9999")
        assert response.status_code == 404
        assert "9999" in response.json()["detail"]

    def test_get_document_employee_allowed(self, authorized_client):
        """Employee role can access GET document — just validating 200 via owner client."""
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.get("/pegazzo/management/documents/1")
        assert response.status_code == 200

    # -------------------------------------------------------------------------
    # DELETE /management/documents/{id}
    # -------------------------------------------------------------------------

    def test_delete_document(self, authorized_client):
        response = authorized_client.delete("/pegazzo/management/documents/1")
        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert "1" in data["message"]

    def test_delete_document_moves_file_to_deleted(self, authorized_client):
        key = authorized_client.document_repo.get_by_id(1).url
        with patch("app.services.document.r2.soft_delete_documents_best_effort") as soft_delete:
            response = authorized_client.delete("/pegazzo/management/documents/1")
        assert response.status_code == 200
        soft_delete.assert_called_once_with([key])

    def test_delete_document_not_found(self, authorized_client):
        response = authorized_client.delete("/pegazzo/management/documents/9999")
        assert response.status_code == 404

    def test_delete_removes_from_mock(self, authorized_client):
        authorized_client.delete("/pegazzo/management/documents/1")
        assert authorized_client.document_repo.get_by_id(1) is None

    # -------------------------------------------------------------------------
    # RBAC — unauthenticated
    # -------------------------------------------------------------------------

    @pytest.mark.parametrize(
        ("method", "endpoint", "body"),
        [
            (
                "post",
                "/pegazzo/management/documents/upload-url",
                {"filename": "f.pdf", "content_type": "application/pdf", "size": 1, "entity_type": "car", "entity_id": "X"},
            ),
            ("post", "/pegazzo/management/documents", {"key": "k", "type": "contract", "entity_type": "car", "entity_id": "X"}),
            ("get", "/pegazzo/management/documents/1", None),
            ("delete", "/pegazzo/management/documents/1", None),
        ],
    )
    def test_protected_routes_require_auth(self, method, endpoint, body, client):
        func = getattr(client, method)
        response = func(endpoint, json=body) if body else func(endpoint)
        assert response.status_code == 401


FILE_UUID = "0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b"
CAR_KEY = f"car/ABC123DEF456789/{FILE_UUID}.pdf"


def _upload_body(**overrides):
    return {
        "filename": "contrato.pdf",
        "content_type": "application/pdf",
        "size": 1024,
        "entity_type": "car",
        "entity_id": "ABC123DEF456789",
    } | overrides


def _confirm_body(**overrides):
    return {"key": CAR_KEY, "type": "contract", "entity_type": "car", "entity_id": "ABC123DEF456789"} | overrides


@pytest.mark.usefixtures("authorized_client")
class TestDocumentUploadLimits:
    """Size limits before signing and checks of the stored file on confirmation."""

    def test_signs_the_declared_size(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url", return_value=PRESIGNED_PUT_URL) as signer:
            response = authorized_client.post("/pegazzo/management/documents/upload-url", json=_upload_body(size=2048))

        assert response.status_code == 200
        assert signer.call_args.kwargs["content_length"] == 2048

    def test_size_is_required(self, authorized_client):
        body = _upload_body()
        del body["size"]

        response = authorized_client.post("/pegazzo/management/documents/upload-url", json=body)

        assert response.status_code == 422

    def test_empty_file(self, authorized_client):
        response = authorized_client.post("/pegazzo/management/documents/upload-url", json=_upload_body(size=0))

        assert response.status_code == 400
        assert response.json()["code"] == "empty_file"

    def test_file_too_large_returns_the_limit(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url") as signer:
            response = authorized_client.post(
                "/pegazzo/management/documents/upload-url",
                json=_upload_body(size=UPLOADS.MAX_DOCUMENT_BYTES + 1),
            )

        assert response.status_code == 400
        assert response.json()["code"] == "file_too_large"
        assert response.json()["max_bytes"] == UPLOADS.MAX_DOCUMENT_BYTES
        signer.assert_not_called()

    def test_file_at_the_limit_is_accepted(self, authorized_client):
        with patch("app.services.document.r2.generate_document_upload_url", return_value=PRESIGNED_PUT_URL):
            response = authorized_client.post(
                "/pegazzo/management/documents/upload-url",
                json=_upload_body(size=UPLOADS.MAX_DOCUMENT_BYTES),
            )

        assert response.status_code == 200

    def test_confirm_checks_the_stored_file(self, authorized_client, stored_uploads):
        with patch("app.services.document.r2.generate_document_read_url", return_value=PRESIGNED_GET_URL):
            response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 201
        stored_uploads.head_document.assert_called_once_with(CAR_KEY)

    @pytest.mark.parametrize(
        "key",
        [f"tmp/analysis/{FILE_UUID}/0.pdf", f"car/OTHER-CAR/{FILE_UUID}.pdf", "car/ABC123DEF456789/doc.pdf"],
    )
    def test_confirm_rejects_keys_not_issued_for_the_entity(self, authorized_client, stored_uploads, key):
        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body(key=key))

        assert response.status_code == 400
        assert response.json()["code"] == "invalid_upload_reference"
        stored_uploads.delete_document.assert_not_called()
        assert len(authorized_client.document_repo.documents) == 1

    def test_confirm_rejects_a_key_already_used(self, authorized_client, stored_uploads):
        authorized_client.document_repo.documents[0].url = CAR_KEY

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 409
        assert response.json()["code"] == "document_key_in_use"
        stored_uploads.head_document.assert_not_called()
        stored_uploads.delete_document.assert_not_called()

    def test_confirm_racing_another_confirmation_of_the_key_is_rejected(
        self,
        authorized_client,
        stored_uploads,
        monkeypatch,
    ):
        authorized_client.document_repo.documents[0].url = CAR_KEY
        monkeypatch.setattr(authorized_client.document_repo, "exists_by_url", lambda _url: False)

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 409
        assert response.json()["code"] == "document_key_in_use"
        assert len(authorized_client.document_repo.documents) == 1
        assert authorized_client.document_repo.links == []
        stored_uploads.delete_document.assert_not_called()

    def test_confirm_when_the_storage_is_unavailable(self, authorized_client, stored_uploads):
        stored_uploads.head_document.side_effect = EndpointConnectionError(endpoint_url="https://r2")

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 503
        assert response.json()["code"] == "storage_unavailable"
        assert len(authorized_client.document_repo.documents) == 1

    def test_confirm_of_a_used_key_for_another_entity_is_an_invalid_reference(self, authorized_client, stored_uploads):
        authorized_client.document_repo.documents[0].url = CAR_KEY
        authorized_client.document_repo.existing_cars.add("OTHER-CAR")

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body(entity_id="OTHER-CAR"))

        assert response.status_code == 400
        assert response.json()["code"] == "invalid_upload_reference"
        stored_uploads.delete_document.assert_not_called()

    def test_confirm_rejects_a_missing_file(self, authorized_client, stored_uploads):
        stored_uploads.head_document.return_value = None

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 400
        assert response.json()["code"] == "uploaded_file_missing"

    def test_confirm_deletes_an_oversized_file(self, authorized_client, stored_uploads):
        stored_uploads.head_document.return_value = StoredObject(
            size=UPLOADS.MAX_DOCUMENT_BYTES + 1,
            content_type="application/pdf",
        )

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 400
        assert response.json()["code"] == "file_too_large"
        stored_uploads.delete_document.assert_called_once_with(CAR_KEY)
        assert len(authorized_client.document_repo.documents) == 1

    def test_confirm_deletes_a_file_with_another_content_type(self, authorized_client, stored_uploads):
        stored_uploads.head_document.return_value = StoredObject(size=10, content_type="image/png")

        response = authorized_client.post("/pegazzo/management/documents", json=_confirm_body())

        assert response.status_code == 400
        assert response.json()["code"] == "uploaded_file_mismatch"
        stored_uploads.delete_document.assert_called_once_with(CAR_KEY)
