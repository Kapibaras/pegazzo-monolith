from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from app.storage.r2 import (
    DownloadedDocument,
    StoredObject,
    copy_document,
    delete_document,
    delete_documents_best_effort,
    delete_image,
    download_document,
    generate_document_upload_url,
    generate_image_upload_url,
    head_document,
    head_image,
    image_key_from_url,
    is_precondition_failed,
)


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, "HeadObject")


@pytest.fixture
def r2_client():
    with patch("app.storage.r2.boto3.client") as mock_boto_client:
        client = MagicMock()
        mock_boto_client.return_value = client
        yield client


class TestUploadUrlContentLength:
    """The presigned PUT signs the content length when given."""

    def test_content_length_is_signed(self, r2_client):
        generate_document_upload_url("tmp/analysis/a/0.jpg", "image/jpeg", content_length=2400000)

        params = r2_client.generate_presigned_url.call_args[1]["Params"]
        assert params["ContentLength"] == 2400000
        assert params["Key"] == "private/tmp/analysis/a/0.jpg"
        assert params["ContentType"] == "image/jpeg"

    def test_content_length_omitted_by_default(self, r2_client):
        generate_document_upload_url("car/X/doc.pdf", "application/pdf")

        assert "ContentLength" not in r2_client.generate_presigned_url.call_args[1]["Params"]


class TestHeadDocument:
    """head_document returns metadata or None."""

    def test_returns_size_content_type_and_etag(self, r2_client):
        r2_client.head_object.return_value = {"ContentLength": 123, "ContentType": "image/png", "ETag": '"abc"'}

        assert head_document("tmp/analysis/a/0.png") == StoredObject(size=123, content_type="image/png", etag='"abc"')
        assert r2_client.head_object.call_args[1]["Key"] == "private/tmp/analysis/a/0.png"

    @pytest.mark.parametrize("code", ["404", "NoSuchKey", "NotFound"])
    def test_returns_none_when_missing(self, r2_client, code):
        r2_client.head_object.side_effect = _client_error(code)

        assert head_document("tmp/analysis/a/0.png") is None

    def test_raises_other_errors(self, r2_client):
        r2_client.head_object.side_effect = _client_error("403")

        with pytest.raises(ClientError):
            head_document("tmp/analysis/a/0.png")


class TestDocumentObjects:
    """download, copy and delete of private documents."""

    def test_download_document(self, r2_client):
        body = MagicMock()
        body.read.return_value = b"data"
        r2_client.get_object.return_value = {"Body": body}

        r2_client.get_object.return_value = {"Body": body, "ETag": '"abc"'}

        assert download_document("tmp/analysis/a/0.pdf") == DownloadedDocument(data=b"data", etag='"abc"')
        assert r2_client.get_object.call_args[1]["Key"] == "private/tmp/analysis/a/0.pdf"

    def test_copy_document_adds_private_prefix(self, r2_client):
        copy_document("tmp/analysis/a/0.pdf", "car/X/uuid.pdf")

        kwargs = r2_client.copy_object.call_args[1]
        assert kwargs["Key"] == "private/car/X/uuid.pdf"
        assert kwargs["CopySource"]["Key"] == "private/tmp/analysis/a/0.pdf"
        assert kwargs["CopySource"]["Bucket"] == kwargs["Bucket"]

    def test_copy_document_only_if_the_etag_matches(self, r2_client):
        copy_document("tmp/analysis/a/0.pdf", "car/X/uuid.pdf", if_match='"abc"')

        assert r2_client.copy_object.call_args[1]["CopySourceIfMatch"] == '"abc"'

    def test_copy_document_without_etag(self, r2_client):
        copy_document("tmp/analysis/a/0.pdf", "car/X/uuid.pdf")

        assert "CopySourceIfMatch" not in r2_client.copy_object.call_args[1]

    @pytest.mark.parametrize(
        ("response", "expected"),
        [
            ({"Error": {"Code": "PreconditionFailed"}}, True),
            ({"Error": {"Code": "Other"}, "ResponseMetadata": {"HTTPStatusCode": 412}}, True),
            ({"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}}, False),
        ],
    )
    def test_is_precondition_failed(self, response, expected):
        assert is_precondition_failed(ClientError(response, "CopyObject")) is expected

    def test_delete_document(self, r2_client):
        delete_document("tmp/analysis/a/0.pdf")

        assert r2_client.delete_object.call_args[1]["Key"] == "private/tmp/analysis/a/0.pdf"

    def test_delete_documents_best_effort_continues_on_error(self, r2_client):
        r2_client.delete_object.side_effect = [RuntimeError("boom"), None]

        assert delete_documents_best_effort(["a", "b"]) == 1
        assert r2_client.delete_object.call_count == 2


class TestImageUploads:
    """Image helpers: signed length, metadata, deletion and URL parsing."""

    def test_image_content_length_is_signed(self, r2_client):
        generate_image_upload_url("car_photo/X/a.jpg", "image/jpeg", content_length=2048)

        params = r2_client.generate_presigned_url.call_args[1]["Params"]
        assert params["ContentLength"] == 2048
        assert params["Key"] == "car_photo/X/a.jpg"

    def test_image_content_length_omitted_by_default(self, r2_client):
        generate_image_upload_url("car_photo/X/a.jpg", "image/jpeg")

        assert "ContentLength" not in r2_client.generate_presigned_url.call_args[1]["Params"]

    def test_head_image_reads_the_images_bucket_without_prefix(self, r2_client):
        r2_client.head_object.return_value = {"ContentLength": 7, "ContentType": "image/png", "ETag": '"e"'}

        with patch("app.storage.r2.R2.IMAGES_BUCKET", "images"):
            assert head_image("car_photo/X/a.png") == StoredObject(size=7, content_type="image/png", etag='"e"')

        r2_client.head_object.assert_called_once_with(Bucket="images", Key="car_photo/X/a.png")

    def test_head_image_returns_none_when_missing(self, r2_client):
        r2_client.head_object.side_effect = _client_error("404")

        assert head_image("car_photo/X/a.png") is None

    def test_delete_image(self, r2_client):
        with patch("app.storage.r2.R2.IMAGES_BUCKET", "images"):
            delete_image("car_photo/X/a.png")

        r2_client.delete_object.assert_called_once_with(Bucket="images", Key="car_photo/X/a.png")

    @pytest.mark.parametrize(
        ("public_url", "url", "expected"),
        [
            ("https://pub.example.com", "https://pub.example.com/car_photo/X/a.png", "car_photo/X/a.png"),
            ("https://pub.example.com/", "https://pub.example.com/car_photo/X/a.png", "car_photo/X/a.png"),
            ("https://pub.example.com", "https://evil.example.com/car_photo/X/a.png", None),
            ("https://pub.example.com", "https://pub.example.com.evil.io/a.png", None),
            ("", "/car_photo/X/a.png", None),
        ],
    )
    def test_image_key_from_url(self, public_url, url, expected):
        with patch("app.storage.r2.R2.PUBLIC_URL", public_url):
            assert image_key_from_url(url) == expected
