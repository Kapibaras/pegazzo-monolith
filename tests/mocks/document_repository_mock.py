from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError

from app.enum.crm import DocumentEntityType
from app.errors.database import DBOperationError
from app.models.document import Document


class DocumentRepositoryMock:
    """Mock implementation of DocumentRepository for testing purposes."""

    def __init__(self):
        """Initialize the mock with a sample document and default existing entities."""
        self._next_id = 1
        self.documents: list[Document] = [
            Document(
                id=1,
                type="contract",
                url="car/ABC123/doc-uuid.pdf",
                category="UNCLASSIFIED",
                status="not_analyzed",
                confidence=None,
                extracted_fields=None,
                expiry_date=None,
                detected_type=None,
                review_reasons=None,
                attempts=0,
                analyzed_at=None,
                model_version=None,
                error_reason=None,
                verified_by=None,
                verified_at=None,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            ),
        ]
        self._next_id = 2
        self.existing_cars: set[str] = {"ABC123DEF456789"}
        self.existing_drivers: set[str] = {"DRV001"}
        self.deleted_drivers: set[str] = set()
        self.existing_guarantors: set[int] = {1}
        self.existing_garages: set[int] = {1}
        self.links: list[dict] = []
        self.raise_on_create = False

    def reset(self):
        """Reset the mock state to its initial values."""
        self.__init__()

    def get_by_id(self, document_id: int) -> Document | None:
        """Return the document with the given ID, or None."""
        return next((d for d in self.documents if d.id == document_id), None)

    def exists_by_url(self, url: str) -> bool:
        """Return True if a document already points to *url*."""
        return any(d.url == url for d in self.documents)

    def car_exists(self, car_id: str) -> bool:
        """Return True if car_id is in the set of known cars."""
        return car_id in self.existing_cars

    def driver_exists(self, driver_id: str) -> bool:
        """Return True if driver_id is a known, non-deleted driver."""
        return driver_id in self.existing_drivers and driver_id not in self.deleted_drivers

    def guarantor_exists(self, guarantor_id: int) -> bool:
        """Return True if guarantor_id is in the set of known guarantors."""
        return guarantor_id in self.existing_guarantors

    def garage_exists(self, garage_id: int) -> bool:
        """Return True if garage_id is in the set of known garages."""
        return garage_id in self.existing_garages

    def create(self, document: Document, *, commit: bool = True) -> Document:  # noqa: ARG002
        """Assign an auto-incremented ID and append the document to the list."""
        if self.raise_on_create:
            raise DBOperationError("Error creating document in the database")
        if any(d.url == document.url for d in self.documents):
            raise IntegrityError("INSERT INTO document", {}, Exception("uq_document_url"))
        document.id = self._next_id
        self._next_id += 1
        document.created_at = datetime.now(UTC)
        document.updated_at = datetime.now(UTC)
        self.documents.append(document)
        return document

    def link_to_car(self, document_id: int, car_id: str, *, commit: bool = True) -> None:  # noqa: ARG002
        """Record a car-document link."""
        self.links.append({"entity_type": DocumentEntityType.CAR, "entity_id": car_id, "document_id": document_id})

    def link_to_driver(self, document_id: int, driver_id: str, *, commit: bool = True) -> None:  # noqa: ARG002
        """Record a driver-document link."""
        self.links.append({"entity_type": DocumentEntityType.DRIVER, "entity_id": driver_id, "document_id": document_id})

    def link_to_guarantor(self, document_id: int, guarantor_id: int, *, commit: bool = True) -> None:  # noqa: ARG002
        """Record a guarantor-document link."""
        self.links.append({"entity_type": DocumentEntityType.GUARANTOR, "entity_id": guarantor_id, "document_id": document_id})

    def link_to_garage(self, document_id: int, garage_id: int, *, commit: bool = True) -> None:  # noqa: ARG002
        """Record a garage-document link."""
        self.links.append({"entity_type": DocumentEntityType.GARAGE, "entity_id": garage_id, "document_id": document_id})

    def delete(self, document: Document) -> None:
        """Remove the document from the in-memory list."""
        self.documents = [d for d in self.documents if d.id != document.id]
