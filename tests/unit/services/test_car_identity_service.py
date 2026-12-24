import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError
from sqlalchemy.exc import IntegrityError

from app.auth import AuthUser
from app.enum.auth import Role
from app.errors.car import CarVinAlreadyExistsException
from app.errors.document_analysis import AnalysisFileChangedException, SectionDocumentRequiredException
from app.models import Document, DocumentAnalysis
from app.repositories.document import DocumentRepository
from app.repositories.document_analysis import DocumentAnalysisRepository
from app.schemas.car import CarIdentitySchema
from app.services.car import CarService
from app.services.document_analysis import DocumentAnalysisService
from app.storage.r2 import StoredObject

OWNER = AuthUser(username="owner1", role=Role.OWNER)
R2 = "app.services.document_analysis.r2"
ETAG = '"etag-identity"'
BODY = {
    "id": "CAR-001",
    "make": "Toyota",
    "model": "Corolla",
    "year": "2022",
    "color": "Blanco",
    "vin": "1HGBH41JXMN109186",
    "plate": "ABC-1234",
    "bodyType": "Sedan",
    "engineType": "Gasoline",
    "transmission": "TA",
    "engineSerialNumber": "ENG123456",
    "odometer": 0,
    "doorsNumber": 4,
    "legalOwnerType": "PERSON",
    "legalOwnerName": "Juan",
    "legalOwnerSurnames": "Garcia Lopez",
    "associateId": 1,
}


class CarRepositoryStandIn:
    """Car repository without the car table: commit and rollback act on the shared session."""

    def __init__(self, db, commit_error: Exception | None = None):
        self.db = db
        self.commit_error = commit_error
        self.added = []

    def get_by_id(self, _car_id):
        return None

    get_by_vin = get_by_plate = get_by_id

    def get_associate_by_id(self, associate_id):
        return SimpleNamespace(id=associate_id)

    def add_car(self, car, _associate):
        self.added.append(car)
        return car

    def commit(self):
        if self.commit_error:
            raise self.commit_error
        self.db.commit()

    def rollback(self):
        self.db.rollback()


@pytest.fixture
def storage():
    with (
        patch(f"{R2}.head_document", return_value=StoredObject(size=10, content_type="image/jpeg", etag=ETAG)) as head,
        patch(f"{R2}.copy_document") as copy,
        patch(f"{R2}.delete_documents_best_effort") as delete,
    ):
        yield {"head": head, "copy": copy, "delete": delete}


def _service(db, commit_error=None) -> CarService:
    analysis_service = DocumentAnalysisService(DocumentAnalysisRepository(db), DocumentRepository(db))
    return CarService(CarRepositoryStandIn(db, commit_error), analysis_service)


def _analysis(db, declared_type="circulation_card", status="analyzed") -> DocumentAnalysis:
    analysis_id = uuid.uuid4()
    analysis = DocumentAnalysis(
        id=analysis_id,
        declared_type=declared_type,
        files=[{"key": f"tmp/analysis/{analysis_id}/0.jpg", "content_type": "image/jpeg", "size": 10, "etag": ETAG}],
        status=status,
        created_by=OWNER.username,
        created_at=datetime.now(UTC),
        extracted_fields={"vin": {"value": "1HGBH41JXMN109186", "check": "pass"}} if status == "analyzed" else None,
    )
    db.add(analysis)
    db.commit()
    return analysis


def _body(*analyses: DocumentAnalysis) -> CarIdentitySchema:
    return CarIdentitySchema(**BODY, analysisIds=[str(a.id) for a in analyses])


def _assert_nothing_promoted(db, *analyses):
    db.expire_all()
    assert db.query(Document).all() == []
    for analysis in analyses:
        assert db.get(DocumentAnalysis, analysis.id).status == analysis.status


@pytest.mark.usefixtures("storage")
class TestCreateIdentityTransaction:
    """The car, its documents and the consumed analyses are saved together or not at all."""

    def test_success_commits_documents_and_consumes_analyses(self, analysis_db, storage):
        card, plates = _analysis(analysis_db), _analysis(analysis_db, "plates", status="uploaded")

        car = _service(analysis_db).create_identity(_body(card, plates), OWNER)

        analysis_db.expire_all()
        assert car.id == "CAR-001"
        assert sorted(d.type for d in analysis_db.query(Document).all()) == ["circulation_card", "plates"]
        assert {analysis_db.get(DocumentAnalysis, a.id).status for a in (card, plates)} == {"consumed"}
        storage["delete"].assert_called_once_with([card.files[0]["key"], plates.files[0]["key"]])

    def test_commit_failure_leaves_nothing_and_deletes_the_copies(self, analysis_db, storage):
        card = _analysis(analysis_db)
        error = IntegrityError("INSERT INTO car", {}, Exception("unique violation"))

        with pytest.raises(IntegrityError):
            _service(analysis_db, commit_error=error).create_identity(_body(card), OWNER)

        _assert_nothing_promoted(analysis_db, card)
        final_key = storage["copy"].call_args.args[1]
        storage["delete"].assert_called_once_with([final_key])

    def test_duplicate_vin_race_is_reported_as_the_duplicate(self, analysis_db):
        card = _analysis(analysis_db)
        diag = SimpleNamespace(table_name="car", message_detail="Key (vin)=(1HGBH41JXMN109186) already exists.")
        error = IntegrityError("INSERT INTO car", {}, SimpleNamespace(diag=diag))

        with pytest.raises(CarVinAlreadyExistsException):
            _service(analysis_db, commit_error=error).create_identity(_body(card), OWNER)

        _assert_nothing_promoted(analysis_db, card)

    def test_duplicate_id_of_another_table_is_not_reported_as_the_car(self, analysis_db):
        card = _analysis(analysis_db)
        diag = SimpleNamespace(table_name="document", message_detail="Key (id)=(123) already exists.")
        error = IntegrityError("INSERT INTO document", {}, SimpleNamespace(diag=diag))

        with pytest.raises(IntegrityError):
            _service(analysis_db, commit_error=error).create_identity(_body(card), OWNER)

        _assert_nothing_promoted(analysis_db, card)

    def test_promotion_failure_leaves_nothing(self, analysis_db, storage):
        card = _analysis(analysis_db)
        storage["copy"].side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "CopyObject")

        with pytest.raises(AnalysisFileChangedException):
            _service(analysis_db).create_identity(_body(card), OWNER)

        _assert_nothing_promoted(analysis_db, card)

    def test_no_car_is_added_without_a_circulation_card(self, analysis_db):
        plates = _analysis(analysis_db, "plates", status="uploaded")
        service = _service(analysis_db)

        with pytest.raises(SectionDocumentRequiredException):
            service.create_identity(_body(plates), OWNER)

        assert service.repository.added == []
        _assert_nothing_promoted(analysis_db, plates)
