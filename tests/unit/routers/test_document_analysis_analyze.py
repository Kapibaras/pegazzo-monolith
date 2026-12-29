import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from app.documents.extraction import get_document_extractor
from app.documents.extraction.base import ExtractionResult
from app.documents.extraction.errors import (
    ExtractionError,
    InputTooLargeError,
    ProviderErrorClass,
    ProviderUnavailableError,
)
from app.documents.extraction.retry import ExtractionRun
from app.documents.quality import QualityResult, get_quality_gate
from app.documents.validation import validate_level1
from app.enum.document import AnalysisEntityType, AnalysisStatus, ExpirySource
from app.main import app
from app.models.car import Car
from app.models.document_analysis import DocumentAnalysis
from app.schemas.document_analysis import AnalysisConflictSchema
from app.services.document_analysis import entity_loader
from app.storage.r2 import DownloadedDocument, StoredObject

URL = "/pegazzo/management/documents/analysis"
RETRIES = "app.services.document_analysis.extract_with_retries"
HEAD = "app.services.document_analysis.r2.head_document"
DOWNLOAD = "app.services.document_analysis.r2.download_document"
ETAG = '"etag-of-the-analyzed-read"'
VIN = "MR2BF8C30P0014382"
CIRCULATION_CARD = {
    "document_type": "TARJETA DE CIRCULACION",
    "owner_type": "PERSON",
    "owner_name": "FLORES RUIZ GABRIELA",
    "owner_given_name": "GABRIELA",
    "owner_surnames": "FLORES RUIZ",
    "plate": "SMU-123-A",
    "vin": VIN,
    "engine_number": "2NR1234567",
    "brand": "TOYOTA",
    "model_line": "YARIS",
    "year": "2023",
    "passengers": "5",
    "validity": "15/03/2027",
}
INE = {
    "document_type": "CREDENCIAL PARA VOTAR",
    "full_name": "HERNANDEZ GARCIA GLORIA",
    "first_surname": "HERNANDEZ",
    "second_surname": "GARCIA",
    "given_name": "GLORIA",
    "curp": "HEGG560427MVZRRL04",
    "clave_elector": "HRGRGL56042730M800",
    "date_of_birth": "27/04/1956",
    "expiry_year": "2033",
    "gender": "M",
}
INSURANCE_POLICY = {
    "insurer": "QUALITAS COMPAÑIA DE SEGUROS, S.A. DE C.V.",
    "policy_number": "EM 44238637",
    "coverage_start": "01/03/2024",
    "coverage_end": "01/03/2025",
    "vin": "3N1CN8AE5RL123456",
    "plates": "SMU123A",
}


def _extraction(fields, detected_type, unreadable=()):
    return ExtractionResult(
        detected_type=detected_type,
        issuing_state=None,
        expiry_source=ExpirySource.PRINTED,
        fields=fields,
        unreadable_fields=list(unreadable),
        model_version="gemini-3.6-flash",
        input_tokens=2000,
        output_tokens=500,
        estimated_cost=0.0034,
        duration_ms=9000,
        pages_sent=1,
    )


def _run(result=None, error=None, attempts=1):
    return ExtractionRun(
        result=result,
        error=error,
        attempts=attempts,
        input_tokens=2000 * attempts,
        output_tokens=500,
        estimated_cost=0.0034,
        duration_ms=9000,
    )


def _analysis(client, declared_type="circulation_card", files=1, owner="testuser", **kwargs):
    analysis_id = uuid4()
    analysis = DocumentAnalysis(
        id=analysis_id,
        declared_type=declared_type,
        files=[
            {"key": f"tmp/analysis/{analysis_id}/{index}.jpg", "content_type": "image/jpeg", "size": 100}
            for index in range(files)
        ],
        status=kwargs.pop("status", AnalysisStatus.UPLOADED.value),
        created_by=owner,
        attempts=kwargs.pop("attempts", 0),
        **kwargs,
    )
    return client.document_analysis_repo.create(analysis)


def _body(analysis, entity_type="car", **extra):
    return {
        "analysis_id": str(analysis.id),
        "declared_type": analysis.declared_type,
        "entity_type": entity_type,
        **extra,
    }


def _stored_level1(fields, declared_type):
    return validate_level1(_extraction(fields, declared_type), declared_type).to_dict()


@pytest.fixture
def storage():
    with (
        patch(HEAD, return_value=StoredObject(size=100, content_type="image/jpeg", etag=ETAG)) as head,
        patch(DOWNLOAD, return_value=DownloadedDocument(data=b"image-bytes", etag=ETAG)) as download,
    ):
        yield head, download


@pytest.fixture
def provider():
    state = {"runs": [], "calls": []}

    async def fake(_extractor, files, declared_type, *, analysis_id):
        state["calls"].append({"files": files, "declared_type": declared_type, "analysis_id": analysis_id})
        return state["runs"].pop(0)

    with patch(RETRIES, new=fake):
        yield state


@pytest.mark.usefixtures("storage")
class TestAcceptable:
    """200 with the form prefill."""

    def test_circulation_card(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        data = response.json()
        assert data["analysis_id"] == str(analysis.id)
        assert data["detected_type"] == "circulation_card"
        assert data["prefill"]["plate"] == "SMU123A"
        assert data["prefill"]["vin"] == VIN
        assert data["fields"]["vin"] == {"value": VIN, "check": "pass"}
        assert data["expiry_date"] == "2027-03-15"
        assert {warning["code"] for warning in data["warnings"]} == {"field_unverified"}
        assert data["warnings"][0] == {
            "code": "field_unverified",
            "field": "engine_number",
            "form_fields": ["engine_serial_number"],
        }
        assert "manual_entry_allowed" not in data

    def test_persists_every_column(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.status == AnalysisStatus.ANALYZED.value
        assert stored.reason is None
        assert stored.detected_type == "circulation_card"
        assert stored.extracted_fields["vin"] == {"value": VIN, "check": "pass"}
        assert stored.prefill["plate"] == "SMU123A"
        assert stored.prefill["expiry_date"] == "2027-03-15"
        assert stored.model_version == "gemini-3.6-flash"
        assert (stored.input_tokens, stored.output_tokens, stored.estimated_cost) == (2000, 500, 0.0034)
        assert stored.duration_ms == 9000
        assert stored.attempts == 1
        assert stored.analysis_started_at is not None
        assert stored.analyzed_at is not None
        assert stored.result["status_code"] == 200
        assert stored.result["body"] == response.json()
        assert stored.result["unreadable_fields"] == []
        assert stored.result["level1"]["fields"]["vin"]["check"] == "pass"

    def test_stores_the_etag_of_the_analyzed_read(self, authorized_client, provider, storage):
        _, download = storage
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.files[0]["etag"] == ETAG
        download.assert_called_once_with(analysis.files[0]["key"])

    def test_ine_with_two_files_for_a_driver(self, authorized_client, provider, storage):
        _, download = storage
        analysis = _analysis(authorized_client, "ine", files=2)
        provider["runs"].append(_run(_extraction(INE, "ine")))

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 200
        assert response.json()["prefill"]["identification_number"] == "HEGG560427MVZRRL04"
        assert download.call_count == 2
        assert len(provider["calls"][0]["files"]) == 2
        assert provider["calls"][0]["analysis_id"] == str(analysis.id)

    def test_ine_for_an_associate(self, authorized_client, provider):
        analysis = _analysis(authorized_client, "ine", files=2)
        provider["runs"].append(_run(_extraction(INE, "ine")))

        response = authorized_client.post(URL, json=_body(analysis, "associate"))

        assert response.status_code == 200
        prefill = response.json()["prefill"]
        assert prefill["curp"] == "HEGG560427MVZRRL04"
        assert prefill["birth_date"] == "1956-04-27"

    def test_admin_can_analyze(self, admin_authorized_client, provider):
        analysis = _analysis(admin_authorized_client, owner="adminuser")
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        response = admin_authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200


@pytest.mark.usefixtures("storage")
class TestNotAcceptable:
    """422 without prefill."""

    def test_wrong_document(self, authorized_client, provider):
        analysis = _analysis(authorized_client, "ine")
        provider["runs"].append(_run(_extraction(INE, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 422
        data = response.json()
        assert data["code"] == "analysis_rejected"
        assert data["reason"] == "wrong_document"
        assert data["manual_entry_allowed"] is False
        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.status == AnalysisStatus.REJECTED.value
        assert stored.reason == "wrong_document"
        assert stored.prefill is None
        assert "manual_entry_allowed" not in stored.result["body"]

    def test_missing_key_fields(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction({**CIRCULATION_CARD, "vin": None}, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 422
        assert response.json()["reason"] == "missing_key_fields"
        assert response.json()["fields"] == ["vin"]
        assert response.json()["manual_entry_allowed"] is True

    def test_validation_failed(self, authorized_client, provider):
        analysis = _analysis(authorized_client, "ine")
        provider["runs"].append(_run(_extraction({**INE, "curp": "HEGG560427MVZRRL0X"}, "ine")))

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 422
        assert response.json()["reason"] == "validation_failed"
        assert "curp" in response.json()["fields"]

    @pytest.mark.parametrize(
        "error",
        [
            ExtractionError("Provider rejected the request (400)", 400, ProviderErrorClass.INPUT),
            InputTooLargeError("The files add up to too many bytes"),
            ExtractionError("The PDF cannot be read"),
        ],
    )
    def test_unreadable_file(self, authorized_client, provider, error):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(error=error))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 422
        assert response.json()["reason"] == "unreadable"
        assert response.json()["manual_entry_allowed"] is True
        assert authorized_client.document_analysis_repo.analyses[analysis.id].status == AnalysisStatus.REJECTED.value

    def test_safety_block(self, authorized_client, provider, caplog):
        analysis = _analysis(authorized_client, "ine")
        error = ExtractionError("blocked", error_class=ProviderErrorClass.CONTENT_BLOCKED, provider_reason="SPII")
        provider["runs"].append(_run(error=error))
        caplog.set_level(logging.INFO)

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 422
        assert response.json()["reason"] == "document_not_processable"
        assert response.json()["manual_entry_allowed"] is True
        [record] = [r for r in caplog.records if r.getMessage().startswith("document_analysis ")]
        assert record.levelno == logging.WARNING
        assert json.loads(record.getMessage().removeprefix("document_analysis "))["provider_reason"] == "SPII"

    def test_quality_gate_rejection(self, authorized_client, provider):
        class BlurryGate:
            def check(self, data, _content_type, _declared_type):
                return QualityResult(data=data, reasons=["blurry"])

        app.dependency_overrides[get_quality_gate] = BlurryGate
        analysis = _analysis(authorized_client)

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 422
        assert response.json()["reason"] == "blurry"
        assert response.json()["reasons"] == ["blurry"]
        assert response.json()["file_index"] == 0
        assert response.json()["fields"] == []
        assert response.json()["detail"] == "The file is not good enough to read; take or upload it again"
        assert response.json()["manual_entry_allowed"] is True
        assert provider["calls"] == []

    def test_quality_gate_reports_every_reason_of_the_rejected_file(self, authorized_client, provider, caplog):
        class SecondFileGate:
            def __init__(self):
                self.calls = 0

            def check(self, data, _content_type, _declared_type):
                self.calls += 1
                if self.calls == 2:
                    return QualityResult(data=data, reasons=["too_dark", "blurry"], metrics={"sharpness_p90": 0.4})
                return QualityResult(data=data, metrics={"sharpness_p90": 12.0})

        app.dependency_overrides[get_quality_gate] = SecondFileGate
        analysis = _analysis(authorized_client, "ine", files=2)
        caplog.set_level(logging.INFO)

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 422
        assert response.json()["reason"] == "too_dark"
        assert response.json()["reasons"] == ["too_dark", "blurry"]
        assert response.json()["file_index"] == 1
        assert provider["calls"] == []
        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.reason == "too_dark"
        [record] = [r for r in caplog.records if r.getMessage().startswith("document_analysis ")]
        entry = json.loads(record.getMessage().removeprefix("document_analysis "))
        assert entry["quality"] == [
            {"file": 0, "reasons": [], "sharpness_p90": 12.0},
            {"file": 1, "reasons": ["too_dark", "blurry"], "sharpness_p90": 0.4},
        ]

    def test_normalized_image_is_sent_with_its_mime_type(self, authorized_client, provider, storage):
        class RotatingGate:
            def check(self, _data, _content_type, _declared_type):
                return QualityResult(data=b"upright-jpeg", mime_type="image/jpeg")

        app.dependency_overrides[get_quality_gate] = RotatingGate
        analysis = _analysis(authorized_client)
        analysis.files = [{**analysis.files[0], "content_type": "image/png"}]
        storage[0].return_value = StoredObject(size=100, content_type="image/png", etag=ETAG)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        authorized_client.post(URL, json=_body(analysis))

        [sent] = provider["calls"][0]["files"]
        assert sent.data == b"upright-jpeg"
        assert sent.mime_type == "image/jpeg"
        assert authorized_client.document_analysis_repo.analyses[analysis.id].files[0]["content_type"] == "image/png"

    def test_other_rejections_list_their_reason(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction({}, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 422
        assert response.json()["reasons"] == [response.json()["reason"]]
        assert response.json()["file_index"] is None


@pytest.mark.usefixtures("storage")
class TestUnavailable:
    """503 after the retry budget, or when the provider cannot serve the request."""

    def test_provider_down_owner(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(error=ProviderUnavailableError("Provider unavailable (503)", 503), attempts=3))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 503
        assert response.json()["code"] == "provider_unavailable"
        assert response.json()["manual_entry_allowed"] is True
        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.status == AnalysisStatus.FAILED.value
        assert stored.reason == "provider_unavailable"
        assert stored.input_tokens == 6000

    def test_provider_down_spends_the_run(self, authorized_client, provider):
        analysis = _analysis(authorized_client, status=AnalysisStatus.FAILED.value, attempts=1)
        provider["runs"].append(_run(error=ProviderUnavailableError("Provider unavailable (503)", 503)))

        authorized_client.post(URL, json=_body(analysis))

        assert authorized_client.document_analysis_repo.analyses[analysis.id].attempts == 2

    @pytest.mark.parametrize("error_class", [ProviderErrorClass.QUOTA_OR_BILLING, ProviderErrorClass.CONFIGURATION])
    def test_service_failures_do_not_spend_the_run(self, authorized_client, provider, error_class):
        analysis = _analysis(authorized_client, status=AnalysisStatus.FAILED.value, attempts=2)
        provider["runs"].append(_run(error=ExtractionError("no", 403, error_class)))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 503
        assert response.json()["manual_entry_allowed"] is True
        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.status == AnalysisStatus.FAILED.value
        assert stored.attempts == 2

    def test_no_provider_call_does_not_spend_the_run(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(error=ProviderUnavailableError("Too many analyses in progress"), attempts=0))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 503
        assert response.json()["code"] == "provider_unavailable"
        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.status == AnalysisStatus.FAILED.value
        assert stored.attempts == 0

    def test_output_limit_spends_the_run(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(error=ExtractionError("cut", None, ProviderErrorClass.OUTPUT_LIMIT)))

        authorized_client.post(URL, json=_body(analysis))

        assert authorized_client.document_analysis_repo.analyses[analysis.id].attempts == 1

    def test_usage_adds_up_over_runs(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        call = {"attempt": 1, "outcome": "transient", "input_tokens": 10}
        failed = replace(_run(error=ProviderUnavailableError("down", 503)), calls=[call])
        ok = replace(_run(_extraction(CIRCULATION_CARD, "circulation_card")), calls=[{**call, "outcome": "ok"}])
        provider["runs"].extend([failed, ok])

        authorized_client.post(URL, json=_body(analysis))
        authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.input_tokens == 4000
        assert stored.output_tokens == 1000
        assert float(stored.estimated_cost) == pytest.approx(0.0068)
        assert stored.duration_ms == 9000
        assert [(c["run"], c["outcome"]) for c in stored.provider_calls] == [(1, "transient"), (2, "ok")]

    def test_provider_down_admin(self, admin_authorized_client, provider):
        analysis = _analysis(admin_authorized_client, owner="adminuser")
        provider["runs"].append(_run(error=ProviderUnavailableError("Provider unavailable (503)", 503)))

        response = admin_authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 503
        assert response.json()["manual_entry_allowed"] is False

    @pytest.mark.parametrize(
        ("error_class", "code", "alert"),
        [
            (ProviderErrorClass.QUOTA_OR_BILLING, "ai_service_unavailable", "ai_provider_quota_or_billing"),
            (ProviderErrorClass.CONFIGURATION, "ai_service_unavailable", "ai_provider_configuration"),
            (ProviderErrorClass.OUTPUT_LIMIT, "extraction_failed", "ai_provider_output_limit"),
        ],
    )
    def test_failures_that_page_ops(self, authorized_client, provider, caplog, error_class, code, alert):
        analysis = _analysis(authorized_client)
        error = ExtractionError("no", 429, error_class, provider_status="RESOURCE_EXHAUSTED", provider_reason="q")
        provider["runs"].append(_run(error=error))
        caplog.set_level(logging.INFO)

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 503
        assert response.json()["code"] == code
        assert response.json()["manual_entry_allowed"] is True
        [record] = [r for r in caplog.records if r.getMessage().startswith("document_analysis ")]
        entry = json.loads(record.getMessage().removeprefix("document_analysis "))
        assert record.levelno == logging.ERROR
        assert entry["alert"] == alert
        assert entry["provider_code"] == 429
        assert entry["provider_status"] == "RESOURCE_EXHAUSTED"

    def test_failed_analysis_is_analyzed_again(self, authorized_client, provider):
        analysis = _analysis(authorized_client, status=AnalysisStatus.FAILED.value, attempts=1)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert authorized_client.document_analysis_repo.analyses[analysis.id].attempts == 2

    def test_re_analysis_cap(self, authorized_client, provider):
        analysis = _analysis(authorized_client, status=AnalysisStatus.FAILED.value, attempts=3)

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_attempts_exceeded"
        assert response.json()["manual_entry_allowed"] is True
        assert provider["calls"] == []


class TestStoredResult:
    """A finished analysis is answered from storage."""

    def test_stored_200_without_calling_the_provider(self, authorized_client, provider):
        body = {"analysis_id": "x", "prefill": {"plate": "SMU123A"}}
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZED.value,
            result={"status_code": 200, "body": body},
        )

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert response.json() == body
        assert provider["calls"] == []

    def test_stored_422_recomputes_manual_entry_for_the_caller(self, admin_authorized_client, provider):
        body = {"detail": "x", "code": "analysis_rejected", "reason": "missing_key_fields", "fields": ["vin"]}
        analysis = _analysis(
            admin_authorized_client,
            owner="adminuser",
            status=AnalysisStatus.REJECTED.value,
            reason="missing_key_fields",
            result={"status_code": 422, "body": body},
        )

        response = admin_authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 422
        assert response.json() == {
            **body,
            "reasons": ["missing_key_fields"],
            "file_index": None,
            "manual_entry_allowed": False,
        }
        assert provider["calls"] == []

    def test_stored_422_with_reasons_is_returned_as_stored(self, authorized_client, provider):
        body = {
            "detail": "x",
            "code": "analysis_rejected",
            "reason": "too_dark",
            "reasons": ["too_dark", "blurry"],
            "fields": [],
            "file_index": 1,
        }
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.REJECTED.value,
            reason="too_dark",
            result={"status_code": 422, "body": body},
        )

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.json() == {**body, "manual_entry_allowed": True}
        assert provider["calls"] == []

    def test_consumed(self, authorized_client):
        analysis = _analysis(authorized_client, status=AnalysisStatus.CONSUMED.value)

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_consumed"

    def test_in_progress(self, authorized_client):
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC),
        )

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_in_progress"

    @pytest.mark.usefixtures("storage")
    def test_stale_claim_is_claimed_again(self, authorized_client, provider):
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC) - timedelta(minutes=5),
            attempts=1,
        )
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert authorized_client.document_analysis_repo.analyses[analysis.id].attempts == 2

    @pytest.mark.usefixtures("storage")
    def test_claim_lost_to_another_request(self, authorized_client, provider):
        analysis = _analysis(authorized_client)

        with patch.object(authorized_client.document_analysis_repo, "claim", return_value=False):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_in_progress"
        assert provider["calls"] == []

    @pytest.mark.usefixtures("storage")
    def test_claim_lost_to_a_request_that_already_finished(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        body = {"analysis_id": str(analysis.id), "prefill": {"plate": "SMU123A"}}

        def finished_elsewhere(*_args):
            analysis.status = AnalysisStatus.ANALYZED.value
            analysis.result = {"status_code": 200, "body": body}
            return False

        with patch.object(authorized_client.document_analysis_repo, "claim", side_effect=finished_elsewhere):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert response.json() == body
        assert provider["calls"] == []

    @pytest.mark.usefixtures("storage")
    def test_a_run_that_lost_its_claim_keeps_the_newer_result(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        newer = {"analysis_id": str(analysis.id), "prefill": {"plate": "NEWER"}}
        repo = authorized_client.document_analysis_repo
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))

        def overtaken(stored, _claimed_at):
            stored.status = AnalysisStatus.ANALYZED.value
            stored.result = {"status_code": 200, "body": newer}
            return False

        with patch.object(repo, "finish", side_effect=overtaken):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert response.json() == newer

    @pytest.mark.usefixtures("storage")
    def test_stale_claim_on_the_last_run_is_not_claimed_again(self, authorized_client, provider):
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC) - timedelta(minutes=5),
            attempts=3,
        )

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_attempts_exceeded"
        assert response.json()["manual_entry_allowed"] is True
        assert authorized_client.document_analysis_repo.analyses[analysis.id].attempts == 3
        assert provider["calls"] == []

    def test_stale_claim_on_the_last_run_is_not_typed_by_an_admin(self, admin_authorized_client):
        analysis = _analysis(
            admin_authorized_client,
            owner="adminuser",
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC) - timedelta(minutes=5),
            attempts=3,
        )

        response = admin_authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["manual_entry_allowed"] is False

    def test_fresh_claim_on_the_last_run_is_still_in_progress(self, authorized_client):
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC),
            attempts=3,
        )

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_in_progress"

    @pytest.mark.usefixtures("storage")
    def test_claim_lost_while_reading_the_files_does_not_call_the_provider(self, authorized_client, provider):
        analysis = _analysis(authorized_client)

        with patch.object(authorized_client.document_analysis_repo, "refresh_claim", return_value=False):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_in_progress"
        assert provider["calls"] == []

    @pytest.mark.usefixtures("storage")
    def test_claim_is_refreshed_right_before_the_provider_call(self, authorized_client):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        seen = []

        async def fake(_extractor, _files, _declared_type, **_options):
            seen.append(repo.analyses[analysis.id].analysis_started_at)
            return _run(_extraction(CIRCULATION_CARD, "circulation_card"))

        with (
            patch(RETRIES, new=fake),
            patch.object(repo, "refresh_claim", wraps=repo.refresh_claim) as refresh,
        ):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        claimed_at, refreshed_at = refresh.call_args.args[1:]
        assert seen == [refreshed_at]
        assert refreshed_at >= claimed_at


class TestPreconditions:
    """400 / 403 / 404 before anything is downloaded."""

    def test_unknown_analysis(self, authorized_client):
        response = authorized_client.post(
            URL,
            json={"analysis_id": str(uuid4()), "declared_type": "ine", "entity_type": "driver"},
        )

        assert response.status_code == 404
        assert response.json()["code"] == "analysis_not_found"

    def test_analysis_of_another_user(self, authorized_client):
        analysis = _analysis(authorized_client, owner="someoneelse")

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 404

    def test_declared_type_mismatch(self, authorized_client):
        analysis = _analysis(authorized_client)

        response = authorized_client.post(URL, json={**_body(analysis), "declared_type": "invoice"})

        assert response.status_code == 400
        assert response.json()["code"] == "declared_type_mismatch"

    def test_type_not_analyzable(self, authorized_client):
        analysis = _analysis(authorized_client, "plates")

        response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 400
        assert response.json()["code"] == "document_type_not_analyzable"

    def test_type_without_extraction_fields_yet(self, authorized_client):
        analysis = _analysis(authorized_client, "driver_license")

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 400
        assert response.json()["code"] == "document_type_not_analyzable"

    def test_type_not_allowed_for_the_entity(self, authorized_client):
        analysis = _analysis(authorized_client, "tax_status_certificate")

        response = authorized_client.post(URL, json=_body(analysis, "driver"))

        assert response.status_code == 400
        assert response.json()["code"] == "document_type_not_allowed"

    def test_unknown_entity_type(self, authorized_client):
        analysis = _analysis(authorized_client)

        response = authorized_client.post(URL, json=_body(analysis, "garage"))

        assert response.status_code == 422

    def test_expired_file(self, authorized_client, provider):
        analysis = _analysis(authorized_client)

        with patch(HEAD, return_value=None):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 400
        assert response.json()["code"] == "analysis_file_missing"
        assert provider["calls"] == []

    def test_content_type_mismatch(self, authorized_client, provider):
        analysis = _analysis(authorized_client)

        with patch(HEAD, return_value=StoredObject(size=100, content_type="application/pdf", etag=ETAG)):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 400
        assert response.json()["code"] == "analysis_file_invalid"
        assert provider["calls"] == []

    @pytest.mark.usefixtures("storage")
    def test_entity_not_found(self, authorized_client, provider):
        analysis = _analysis(authorized_client)

        response = authorized_client.post(URL, json=_body(analysis, entity_id="CAR-404"))

        assert response.status_code == 404
        assert response.json()["code"] == "entity_not_found"
        assert provider["calls"] == []

    def test_employee_forbidden(self, employee_authorized_client):
        analysis = _analysis(employee_authorized_client, owner="employeeuser")

        response = employee_authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 403

    def test_too_many_related_analyses(self, authorized_client):
        analysis = _analysis(authorized_client)

        response = authorized_client.post(
            URL,
            json=_body(analysis, related_analysis_ids=[str(uuid4()) for _ in range(11)]),
        )

        assert response.status_code == 422


@pytest.mark.usefixtures("storage")
class TestRegistrationContext:
    """Related analyses and the existing entity are cross-checked."""

    def _card(self, client, **kwargs):
        return _analysis(
            client,
            status=kwargs.pop("status", AnalysisStatus.ANALYZED.value),
            analyzed_at=datetime.now(UTC),
            result={"status_code": 200, "body": {}, "level1": _stored_level1(CIRCULATION_CARD, "circulation_card")},
            **kwargs,
        )

    def test_related_card_with_another_vin_rejects_without_manual_entry(self, authorized_client, provider):
        card = self._card(authorized_client)
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))

        response = authorized_client.post(URL, json=_body(policy, related_analysis_ids=[str(card.id)]))

        assert response.status_code == 422
        data = response.json()
        assert (data["reason"], data["fields"]) == ("cross_check_conflict", ["vin"])
        assert data["manual_entry_allowed"] is False
        stored = authorized_client.document_analysis_repo.analyses[policy.id]
        assert (stored.status, stored.reason) == (AnalysisStatus.REJECTED.value, "cross_check_conflict")

    @pytest.mark.parametrize(
        "kwargs",
        [{"owner": "someoneelse"}, {"status": AnalysisStatus.REJECTED.value}, {"status": AnalysisStatus.CONSUMED.value}],
    )
    def test_foreign_or_unusable_related_analyses_are_ignored(self, authorized_client, provider, kwargs):
        card = self._card(authorized_client, **kwargs)
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))

        response = authorized_client.post(
            URL,
            json=_body(policy, related_analysis_ids=[str(card.id), str(uuid4()), str(policy.id)]),
        )

        assert response.status_code == 200

    def test_most_recent_related_analysis_of_a_type_wins(self, authorized_client, provider):
        old = self._card(authorized_client)
        old.analyzed_at = datetime.now(UTC) - timedelta(hours=1)
        new = self._card(authorized_client)
        new.result["level1"] = _stored_level1({**CIRCULATION_CARD, "vin": "3N1CN8AE5RL123456"}, "circulation_card")
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))

        response = authorized_client.post(
            URL,
            json=_body(policy, related_analysis_ids=[str(new.id), str(old.id)]),
        )

        assert response.status_code == 200

    def test_existing_car_is_cross_checked(self, authorized_client, provider):
        authorized_client.car_repo.cars.append(Car(id="CAR-1", vin=VIN, plate="SMU123A"))
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))

        response = authorized_client.post(URL, json=_body(policy, entity_id="CAR-1"))

        assert response.status_code == 422
        assert response.json()["reason"] == "cross_check_conflict"


@pytest.mark.usefixtures("storage")
class TestNewContext:
    """A stored result is validated again, without the provider, when the request brings another context."""

    def _card(self, client, vin=VIN):
        return _analysis(
            client,
            status=AnalysisStatus.ANALYZED.value,
            analyzed_at=datetime.now(UTC),
            result={
                "status_code": 200,
                "body": {},
                "level1": _stored_level1({**CIRCULATION_CARD, "vin": vin}, "circulation_card"),
            },
        )

    def test_a_new_related_document_is_cross_checked(self, authorized_client, provider):
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        assert authorized_client.post(URL, json=_body(policy)).status_code == 200
        card = self._card(authorized_client)

        response = authorized_client.post(URL, json=_body(policy, related_analysis_ids=[str(card.id)]))

        assert response.status_code == 422
        assert (response.json()["reason"], response.json()["fields"]) == ("cross_check_conflict", ["vin"])
        assert len(provider["calls"]) == 1
        stored = authorized_client.document_analysis_repo.analyses[policy.id]
        assert stored.result["context"]["related_analysis_ids"] == [str(card.id)]
        assert stored.attempts == 1

    def test_a_conflict_is_cleared_when_the_related_document_is_fixed(self, authorized_client, provider):
        wrong_card = self._card(authorized_client)
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        first = authorized_client.post(URL, json=_body(policy, related_analysis_ids=[str(wrong_card.id)]))
        assert first.json()["reason"] == "cross_check_conflict"
        fixed_card = self._card(authorized_client, vin=INSURANCE_POLICY["vin"])

        response = authorized_client.post(URL, json=_body(policy, related_analysis_ids=[str(fixed_card.id)]))

        assert response.status_code == 200
        assert len(provider["calls"]) == 1
        assert authorized_client.document_analysis_repo.analyses[policy.id].status == AnalysisStatus.ANALYZED.value

    def test_the_same_context_returns_the_stored_result(self, authorized_client, provider):
        card = self._card(authorized_client)
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        body = _body(policy, related_analysis_ids=[str(card.id)])
        first = authorized_client.post(URL, json=body)

        with patch("app.services.document_analysis.validate_level2") as level2:
            again = authorized_client.post(URL, json=body)

        assert again.json() == first.json()
        level2.assert_not_called()

    def test_a_rejection_of_the_document_itself_stays_final(self, authorized_client, provider):
        policy = _analysis(
            authorized_client,
            "insurance_policy",
            status=AnalysisStatus.REJECTED.value,
            reason="wrong_document",
            result={"status_code": 422, "body": {"reason": "wrong_document"}, "level1": {"fields": {}, "reasons": []}},
        )
        card = self._card(authorized_client)

        response = authorized_client.post(URL, json=_body(policy, related_analysis_ids=[str(card.id)]))

        assert response.status_code == 422
        assert response.json()["reason"] == "wrong_document"
        assert provider["calls"] == []

    def test_a_related_document_that_was_still_running_is_cross_checked_later(self, authorized_client, provider):
        card = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC),
            result={"status_code": 200, "body": {}, "level1": _stored_level1(CIRCULATION_CARD, "circulation_card")},
        )
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        body = _body(policy, related_analysis_ids=[str(card.id)])
        assert authorized_client.post(URL, json=body).status_code == 200
        card.status = AnalysisStatus.ANALYZED.value

        response = authorized_client.post(URL, json=body)

        assert response.status_code == 422
        assert (response.json()["reason"], response.json()["fields"]) == ("cross_check_conflict", ["vin"])
        assert len(provider["calls"]) == 1

    def test_a_conflict_is_cleared_when_the_saved_entity_is_corrected(self, authorized_client, provider):
        car = Car(id="CAR-1", vin=VIN, plate="SMU123A")
        authorized_client.car_repo.cars.append(car)
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        body = _body(policy, entity_id="CAR-1")
        assert authorized_client.post(URL, json=body).json()["reason"] == "cross_check_conflict"
        car.vin = INSURANCE_POLICY["vin"]

        response = authorized_client.post(URL, json=body)

        assert response.status_code == 200
        assert len(provider["calls"]) == 1
        context = authorized_client.document_analysis_repo.analyses[policy.id].result["context"]
        assert context["entity_values"] == {"plate": "SMU123A", "vin": INSURANCE_POLICY["vin"]}

    def test_entity_columns_that_are_not_cross_checked_keep_the_stored_result(self, authorized_client, provider):
        car = Car(id="CAR-1", vin=INSURANCE_POLICY["vin"], plate="SMU123A", color="Blanco")
        authorized_client.car_repo.cars.append(car)
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        body = _body(policy, entity_id="CAR-1")
        first = authorized_client.post(URL, json=body)
        car.color = "Negro"

        with patch("app.services.document_analysis.validate_level2") as level2:
            again = authorized_client.post(URL, json=body)

        assert again.json() == first.json()
        level2.assert_not_called()

    def test_an_analysis_consumed_meanwhile_is_not_overwritten(self, authorized_client, provider):
        policy = _analysis(authorized_client, "insurance_policy")
        provider["runs"].append(_run(_extraction(INSURANCE_POLICY, "insurance_policy")))
        authorized_client.post(URL, json=_body(policy))
        card = self._card(authorized_client)
        repo = authorized_client.document_analysis_repo

        def consumed_meanwhile(stored, _expected):
            stored.status = AnalysisStatus.CONSUMED.value
            return False

        with patch.object(repo, "store_reevaluation", side_effect=consumed_meanwhile):
            response = authorized_client.post(URL, json=_body(policy, related_analysis_ids=[str(card.id)]))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_consumed"


@pytest.mark.usefixtures("storage")
class TestRetriesEndToEnd:
    """The real retry helper with a fake extractor."""

    def test_504_then_success_is_recovered(self, authorized_client):
        class FlakyExtractor:
            def __init__(self):
                self.options = []

            async def extract(self, _files, _declared_type, options=None):
                self.options.append(options)
                if len(self.options) == 1:
                    raise ProviderUnavailableError("Provider unavailable (504)", 504)
                return _extraction(CIRCULATION_CARD, "circulation_card")

        extractor = FlakyExtractor()
        app.dependency_overrides[get_document_extractor] = lambda: extractor
        analysis = _analysis(authorized_client)

        with patch("app.documents.extraction.retry.ExtractionConfig.RETRY_WAITS", (0.0, 0.0)):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert [o.attempt for o in extractor.options] == [1, 2]
        assert authorized_client.document_analysis_repo.analyses[analysis.id].attempts == 1

    def test_billing_failure_pauses_the_provider_for_the_next_analyses(self, authorized_client, breaker):
        class BillingExtractor:
            def __init__(self):
                self.calls = 0

            async def extract(self, _files, _declared_type, _options=None):
                self.calls += 1
                msg = "Provider quota or billing (429)"
                raise ExtractionError(msg, 429, ProviderErrorClass.QUOTA_OR_BILLING)

        extractor = BillingExtractor()
        app.dependency_overrides[get_document_extractor] = lambda: extractor
        first = _analysis(authorized_client)
        second = _analysis(authorized_client)

        responses = [authorized_client.post(URL, json=_body(a)) for a in (first, second)]

        assert [r.status_code for r in responses] == [503, 503]
        assert {r.json()["code"] for r in responses} == {"ai_service_unavailable"}
        assert extractor.calls == 1
        assert breaker.opened is True
        repo = authorized_client.document_analysis_repo
        assert [(repo.analyses[a.id].status, repo.analyses[a.id].attempts) for a in (first, second)] == [
            (AnalysisStatus.FAILED.value, 0),
            (AnalysisStatus.FAILED.value, 0),
        ]


class TestContract:
    """The published contract matches the bodies the endpoint returns."""

    def test_responses_are_documented(self, client):
        responses = client.get("/openapi.json").json()["paths"][URL]["post"]["responses"]
        schemas = client.get("/openapi.json").json()["components"]["schemas"]

        assert {"200", "400", "403", "404", "409", "422", "500", "503"} <= set(responses)
        assert responses["409"]["content"]["application/json"]["schema"]["$ref"].endswith("AnalysisConflictSchema")
        assert "manual_entry_allowed" not in schemas["AnalysisConflictSchema"].get("required", [])
        assert "cross_check_conflict" in schemas["AnalysisRejectedSchema"]["properties"]["reason"]["description"]

    def test_conflict_bodies_match_the_schema(self, authorized_client):
        analysis = _analysis(authorized_client, status=AnalysisStatus.CONSUMED.value)

        body = authorized_client.post(URL, json=_body(analysis)).json()

        assert AnalysisConflictSchema.model_validate(body).code == "analysis_consumed"


@pytest.mark.usefixtures("storage")
class TestLogging:
    """One structured line per request, without document data."""

    def test_line_has_steps_and_no_values(self, authorized_client, provider, caplog):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))
        caplog.set_level(logging.INFO)

        authorized_client.post(URL, json=_body(analysis))

        [record] = [r for r in caplog.records if r.getMessage().startswith("document_analysis ")]
        entry = json.loads(record.getMessage().removeprefix("document_analysis "))
        assert entry["outcome"] == "analyzed"
        assert entry["status_code"] == 200
        assert entry["attempts"] == 1
        assert set(entry["steps_ms"]) == {"preconditions", "download", "quality", "extraction", "validation", "persist"}
        assert VIN not in record.getMessage()
        assert "SMU" not in record.getMessage()

    def test_database_connection_is_released_during_the_provider_call(self, authorized_client):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        seen = []

        async def fake(_extractor, _files, _declared_type, **_options):
            seen.append(repo.released_connections)
            return _run(_extraction(CIRCULATION_CARD, "circulation_card"))

        with patch(RETRIES, new=fake):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 200
        assert seen == [1]

    def test_stored_results_keep_the_connection(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        provider["runs"].append(_run(_extraction(CIRCULATION_CARD, "circulation_card")))
        authorized_client.post(URL, json=_body(analysis))
        repo = authorized_client.document_analysis_repo
        repo.released_connections = 0

        authorized_client.post(URL, json=_body(analysis))

        assert repo.released_connections == 0
        assert len(provider["calls"]) == 1


@pytest.mark.usefixtures("storage")
class TestClaimGivenBack:
    """An error gives the claim back: refunded with the previous status before the provider, charged after it."""

    def test_error_before_the_provider_restores_uploaded(self, authorized_client, provider):
        analysis = _analysis(authorized_client)

        with patch(DOWNLOAD, side_effect=RuntimeError("storage down")), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert (stored.status, stored.attempts, stored.analysis_started_at) == ("uploaded", 0, None)
        assert provider["calls"] == []

    def test_error_before_the_provider_keeps_a_failed_analysis_failed(self, authorized_client, provider):
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.FAILED.value,
            reason="provider_unavailable",
            attempts=1,
        )

        with patch(DOWNLOAD, side_effect=RuntimeError("storage down")), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert (stored.status, stored.reason, stored.attempts) == ("failed", "provider_unavailable", 1)
        assert provider["calls"] == []

    def test_error_before_the_provider_on_a_stale_claim_restores_uploaded(self, authorized_client, provider):
        analysis = _analysis(
            authorized_client,
            status=AnalysisStatus.ANALYZING.value,
            analysis_started_at=datetime.now(UTC) - timedelta(minutes=5),
            attempts=1,
        )

        with patch(DOWNLOAD, side_effect=RuntimeError("storage down")), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert (stored.status, stored.attempts, stored.analysis_started_at) == ("uploaded", 1, None)
        assert provider["calls"] == []

    def test_error_refreshing_the_claim_gives_it_back_whichever_time_was_stored(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        real_refresh = repo.refresh_claim

        def refresh_then_fail(target, claimed_at, now):
            real_refresh(target, claimed_at, now)
            raise RuntimeError("refresh failed after the commit")

        with patch.object(repo, "refresh_claim", side_effect=refresh_then_fail), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        assert (analysis.status, analysis.attempts, analysis.analysis_started_at) == ("uploaded", 0, None)
        assert provider["calls"] == []

    def test_error_reading_the_claimed_analysis_gives_the_claim_back(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        reads = iter([analysis])

        def get(_analysis_id):
            try:
                return next(reads)
            except StopIteration:
                raise RuntimeError("db down") from None

        with patch.object(repo, "get", side_effect=get), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        assert (analysis.status, analysis.attempts, analysis.analysis_started_at) == ("uploaded", 0, None)
        assert provider["calls"] == []

    def test_claimed_analysis_deleted_meanwhile_is_not_found(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        reads = iter([analysis, None])

        with patch.object(repo, "get", side_effect=lambda _analysis_id: next(reads)):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 404
        assert (analysis.status, analysis.attempts) == ("uploaded", 0)
        assert provider["calls"] == []

    def test_unexpected_error_in_the_extraction_is_charged(self, authorized_client):
        analysis = _analysis(authorized_client)

        with patch(RETRIES, side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert (stored.status, stored.attempts, stored.analysis_started_at) == ("failed", 1, None)

    @pytest.mark.parametrize("target", ["app.services.document_analysis.validate_level1", "finish"])
    def test_error_after_a_paid_call_is_charged_and_capped(self, authorized_client, provider, target):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        provider["runs"].extend(_run(_extraction(CIRCULATION_CARD, "circulation_card")) for _ in range(3))
        broken = (
            patch.object(repo, "finish", side_effect=RuntimeError("boom"))
            if target == "finish"
            else patch(target, side_effect=RuntimeError("boom"))
        )

        with broken:
            for _ in range(3):
                with pytest.raises(RuntimeError):
                    authorized_client.post(URL, json=_body(analysis))
            capped = authorized_client.post(URL, json=_body(analysis))

        stored = repo.analyses[analysis.id]
        assert (stored.status, stored.attempts) == ("failed", 3)
        assert len(provider["calls"]) == 3
        assert capped.status_code == 409
        assert capped.json()["code"] == "analysis_attempts_exceeded"
        assert capped.json()["manual_entry_allowed"] is True

    def test_error_after_a_run_without_provider_call_is_refunded(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        repo = authorized_client.document_analysis_repo
        provider["runs"].append(
            _run(error=ExtractionError("Breaker open", error_class=ProviderErrorClass.CIRCUIT_OPEN), attempts=0),
        )

        with patch.object(repo, "finish", side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
            authorized_client.post(URL, json=_body(analysis))

        assert (repo.analyses[analysis.id].status, repo.analyses[analysis.id].attempts) == ("uploaded", 0)


class TestDownload:
    """A file that disappears between the checks and the download."""

    def test_missing_on_download(self, authorized_client, provider):
        analysis = _analysis(authorized_client)
        missing = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

        with (
            patch(HEAD, return_value=StoredObject(size=100, content_type="image/jpeg", etag=ETAG)),
            patch(DOWNLOAD, side_effect=missing),
        ):
            response = authorized_client.post(URL, json=_body(analysis))

        assert response.status_code == 400
        assert response.json()["code"] == "analysis_file_missing"
        stored = authorized_client.document_analysis_repo.analyses[analysis.id]
        assert stored.status == AnalysisStatus.UPLOADED.value
        assert stored.attempts == 0
        assert provider["calls"] == []

    def test_other_storage_errors_propagate(self, authorized_client):
        analysis = _analysis(authorized_client)
        denied = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")

        with (
            patch(HEAD, return_value=StoredObject(size=100, content_type="image/jpeg", etag=ETAG)),
            patch(DOWNLOAD, side_effect=denied),
            pytest.raises(ClientError),
        ):
            authorized_client.post(URL, json=_body(analysis))


class TestEntityLoader:
    """Lookup of the existing entity per form."""

    @staticmethod
    def _loader():
        car_repository, driver_repository, guarantor_repository = Mock(), Mock(), Mock()
        return entity_loader(car_repository, driver_repository, guarantor_repository), (
            car_repository,
            driver_repository,
            guarantor_repository,
        )

    def test_car_and_driver(self):
        load, (cars, drivers, _) = self._loader()

        load(AnalysisEntityType.CAR, "CAR-1")
        load(AnalysisEntityType.DRIVER, "CD-1")

        cars.get_by_id.assert_called_once_with("CAR-1")
        drivers.get_by_id.assert_called_once_with("CD-1")

    def test_guarantor_and_associate_use_numeric_ids(self):
        load, (cars, _, guarantors) = self._loader()

        load(AnalysisEntityType.GUARANTOR, "7")
        load(AnalysisEntityType.ASSOCIATE, "3")

        guarantors.get_by_id.assert_called_once_with(7)
        cars.get_associate_by_id.assert_called_once_with(3)

    @pytest.mark.parametrize("entity_type", [AnalysisEntityType.GUARANTOR, AnalysisEntityType.ASSOCIATE])
    @pytest.mark.parametrize("entity_id", ["abc", "\u00b2", "\u0661\u0662", "\uff17"])
    def test_non_numeric_id_is_not_found(self, entity_type, entity_id):
        load, (cars, _, guarantors) = self._loader()

        assert load(entity_type, entity_id) is None
        guarantors.get_by_id.assert_not_called()
        cars.get_associate_by_id.assert_not_called()
