import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import select

from app.auth import AuthUser
from app.database.base import Base
from app.enum.auth import Role
from app.enum.crm import CarStatus
from app.errors.document_analysis import AnalysisFileChangedException
from app.models import Document, DocumentAnalysis, car_document_table, driver_document_table
from app.repositories.car import CarRepository
from app.repositories.document import DocumentRepository
from app.repositories.document_analysis import DocumentAnalysisRepository
from app.schemas.car import CarInvoiceSectionSchema
from app.services.car import CarService
from app.services.document_analysis import DocumentAnalysisService
from app.storage.r2 import StoredObject

OWNER = AuthUser(username="owner1", role=Role.OWNER)
CAR_ID = "CAR-001"
R2 = "app.services.document_analysis.r2"
ETAG = '"etag-invoice"'
LIQUIDATED = {"isFinancedLiquidated": True, "billNumber": "FAC-100", "unitBillingValue": 250000}


class SectionCarRepository(CarRepository):
    """Car repository over the shared SQLite session, with the car row kept in memory (no car table)."""

    def __init__(self, db, commit_error: Exception | None = None):
        super().__init__(db)
        self.car = SimpleNamespace(
            id=CAR_ID,
            status=CarStatus.AVAILABLE,
            deleted_at=None,
            is_financed_liquidated=None,
            bill_number=None,
            unit_billing_value=None,
            agency_color=None,
        )
        self.commit_error = commit_error

    def get_by_id_for_update(self, car_id):
        return self.car if car_id == CAR_ID else None

    def commit(self):
        if self.commit_error:
            raise self.commit_error
        self.db.commit()


@pytest.fixture
def db(analysis_db):
    bind = analysis_db.get_bind()
    for table in Base.metadata.sorted_tables:
        if any(fk.column.table is Document.__table__ for fk in table.foreign_keys):
            table.create(bind, checkfirst=True)
    return analysis_db


@pytest.fixture
def storage():
    with (
        patch(f"{R2}.head_document", return_value=StoredObject(size=10, content_type="image/jpeg", etag=ETAG)),
        patch(f"{R2}.copy_document") as copy,
        patch(f"{R2}.delete_documents_best_effort") as delete,
        patch("app.services.car.r2.soft_delete_documents_best_effort") as soft_delete,
    ):
        yield {"copy": copy, "delete": delete, "soft_delete": soft_delete}


def _service(db, commit_error=None) -> CarService:
    analysis_service = DocumentAnalysisService(DocumentAnalysisRepository(db), DocumentRepository(db))
    service = CarService(SectionCarRepository(db, commit_error), analysis_service)
    service.get_car = lambda car_id: car_id
    return service


def _analysis(db) -> DocumentAnalysis:
    analysis_id = uuid.uuid4()
    analysis = DocumentAnalysis(
        id=analysis_id,
        declared_type="invoice",
        files=[{"key": f"tmp/analysis/{analysis_id}/0.pdf", "content_type": "image/jpeg", "size": 10, "etag": ETAG}],
        status="analyzed",
        created_by=OWNER.username,
        created_at=datetime.now(UTC),
        extracted_fields={"invoice_number": {"value": "FAC-100", "check": "pass"}},
        result={"context": {"entity_type": "car", "entity_id": CAR_ID}},
    )
    db.add(analysis)
    db.commit()
    return analysis


def _linked_invoice(db, url="car/CAR-001/old-invoice.pdf", *, driver_too=False) -> Document:
    document = Document(type="invoice", url=url, category="unclassified")
    db.add(document)
    db.flush()
    db.execute(car_document_table.insert().values(car_id=CAR_ID, document_id=document.id))
    if driver_too:
        db.execute(driver_document_table.insert().values(driver_id="CD-1", document_id=document.id))
    db.commit()
    return document


def _linked_ids(db) -> list[int]:
    return sorted(db.execute(select(car_document_table.c.document_id)).scalars())


def _body(*analyses) -> CarInvoiceSectionSchema:
    return CarInvoiceSectionSchema(**LIQUIDATED, analysisIds=[str(a.id) for a in analyses])


@pytest.mark.usefixtures("storage")
class TestInvoiceSectionTransaction:
    """The section data, its documents, the replaced ones and the consumed analyses change together or not at all."""

    def test_success_replaces_the_old_invoice_after_the_commit(self, db, storage):
        old = _linked_invoice(db)
        analysis = _analysis(db)

        _service(db).save_invoice_section(CAR_ID, _body(analysis), OWNER)

        db.expire_all()
        new = db.query(Document).filter(Document.analysis_id == analysis.id).one()
        assert _linked_ids(db) == [new.id]
        assert db.get(Document, old.id) is None
        assert db.get(DocumentAnalysis, analysis.id).status == "consumed"
        storage["soft_delete"].assert_called_once_with([old.url])

    def test_document_used_elsewhere_is_only_unlinked(self, db, storage):
        old = _linked_invoice(db, driver_too=True)
        analysis = _analysis(db)

        _service(db).save_invoice_section(CAR_ID, _body(analysis), OWNER)

        db.expire_all()
        assert db.get(Document, old.id) is not None
        assert old.id not in _linked_ids(db)
        storage["soft_delete"].assert_called_once_with([])

    def test_commit_failure_changes_nothing(self, db, storage):
        old = _linked_invoice(db)
        analysis = _analysis(db)

        with pytest.raises(RuntimeError):
            _service(db, commit_error=RuntimeError("commit failed")).save_invoice_section(CAR_ID, _body(analysis), OWNER)

        db.expire_all()
        assert _linked_ids(db) == [old.id]
        assert db.query(Document).count() == 1
        assert db.get(DocumentAnalysis, analysis.id).status == "analyzed"
        storage["delete"].assert_called_once_with([storage["copy"].call_args.args[1]])
        storage["soft_delete"].assert_not_called()

    def test_promotion_failure_changes_nothing(self, db, storage):
        old = _linked_invoice(db)
        analysis = _analysis(db)
        storage["copy"].side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "CopyObject")

        with pytest.raises(AnalysisFileChangedException):
            _service(db).save_invoice_section(CAR_ID, _body(analysis), OWNER)

        db.expire_all()
        assert _linked_ids(db) == [old.id]
        assert db.get(DocumentAnalysis, analysis.id).status == "analyzed"
        storage["soft_delete"].assert_not_called()
