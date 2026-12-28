import re
from datetime import UTC, datetime

from app.enum.balance import SortOrder
from app.enum.crm import CarSortBy, CarStatus
from app.models.car import Associate, Car, Insurance
from app.models.car_tire import CarTire
from app.models.contract import Contract
from app.models.document import Document
from tests.mocks.search import ranked_matches

_YEAR_RE = re.compile(r"\b(\d{4})\b")

_DEFAULT_INSURANCE = Insurance(id=1, name="AXA", telephones=["+521234567890"])
_DEFAULT_ASSOCIATE = Associate(id=1, name="Juan", surnames="Pérez", telephones=["+521234567890"])


class CarRepositoryMock:
    """Car repository mock class."""

    def __init__(self):
        """Initialize the mock with default insurance and associate data."""
        self.cars: list[Car] = []
        self.insurances: list[Insurance] = [_DEFAULT_INSURANCE]
        self.associates: list[Associate] = [_DEFAULT_ASSOCIATE]
        self.us_associate_ids: set[int] = set()
        self.car_documents: dict[str, list[Document]] = {}
        self.contracts: list[Contract] = []
        self.history_car_ids: set[str] = set()
        self.hard_deleted_ids: list[str] = []
        self.pending_cars: list[Car] = []
        self.document_repo = None
        self.unlinked: list[tuple[str, int]] = []

    def reset(self):
        """Reset the mock state to its initial values."""
        self.cars = []
        self.insurances = [_DEFAULT_INSURANCE]
        self.associates = [_DEFAULT_ASSOCIATE]
        self.us_associate_ids = set()
        self.car_documents = {}
        self.contracts = []
        self.history_car_ids = set()
        self.hard_deleted_ids = []
        self.pending_cars = []
        self.unlinked = []

    def get_by_id(self, car_id: str) -> Car | None:
        """Return the car with the given ID, or None."""
        return next((c for c in self.cars if c.id == car_id), None)

    def get_by_id_for_update(self, car_id: str) -> Car | None:
        """Return the car with the given ID, or None."""
        return self.get_by_id(car_id)

    def unlink_car_document(self, car_id: str, document: Document) -> str | None:
        """Unlink the document from the car and drop it, returning its key."""
        self.unlinked.append((car_id, document.id))
        self.car_documents[car_id] = [d for d in self.car_documents.get(car_id, []) if d.id != document.id]
        if self.document_repo is not None:
            self.document_repo.links = [
                link
                for link in self.document_repo.links
                if not (link["entity_id"] == car_id and link["document_id"] == document.id)
            ]
            self.document_repo.documents = [d for d in self.document_repo.documents if d.id != document.id]
        return document.url

    def add_tire(self, tire: CarTire) -> None:
        """Attach the tire to its car."""
        car = self.get_by_id(tire.car_id)
        car.tires.append(tire)

    def get_by_vin(self, vin: str, exclude_id: str | None = None) -> Car | None:
        """Return the car with the given VIN, or None."""
        return next((c for c in self.cars if c.vin == vin and c.id != exclude_id), None)

    def get_by_plate(self, plate: str, exclude_id: str | None = None) -> Car | None:
        """Return the car with the given plate, or None."""
        return next((c for c in self.cars if c.plate == plate and c.id != exclude_id), None)

    def update_car(self, car: Car) -> Car:
        """Return the car; the in-memory object is already updated."""
        return car

    def has_history(self, car_id: str) -> bool:
        """Return True if the car was flagged as having history."""
        return car_id in self.history_car_ids

    def soft_delete_car(self, car: Car) -> Car:
        """Mark the car as soft-deleted and record the call."""
        car.deleted_at = datetime.now(tz=UTC)
        return car

    def hard_delete_car(self, car: Car) -> list[str]:
        """Remove the car and return the keys of its documents."""
        self.cars = [c for c in self.cars if c.id != car.id]
        self.hard_deleted_ids.append(car.id)
        return [d.url for d in self.car_documents.pop(car.id, [])]

    def get_insurance_by_id(self, insurance_id: int) -> Insurance | None:
        """Return the insurance provider with the given ID, or None."""
        return next((i for i in self.insurances if i.id == insurance_id), None)

    def get_associate_by_id(self, associate_id: int) -> Associate | None:
        """Return the associate with the given ID, or None."""
        return next((a for a in self.associates if a.id == associate_id), None)

    def add_car(self, car: Car, associate: Associate) -> Car:
        """Append the car linked to its associate; it is dropped again by ``rollback``."""
        car.associate = [associate]
        self.cars.append(car)
        self.pending_cars.append(car)
        return car

    def commit(self) -> None:
        """Keep the cars added since the last commit."""
        self.pending_cars = []

    def rollback(self) -> None:
        """Drop the cars added since the last commit."""
        self.cars = [c for c in self.cars if c not in self.pending_cars]
        self.pending_cars = []

    def filter_cars(
        self,
        status: CarStatus | None,
        search: str | None,
        year: str | None,
        archived: bool,
        associate_id: int | None = None,
    ) -> list[Car]:
        """Return cars matching the given filters with fuzzy-search precedence."""
        result = [
            c
            for c in self.cars
            if c.deleted_at is None
            and (c.status == CarStatus.ARCHIVED) == archived
            and (not status or c.status == status)
            and (associate_id is None or any(a.id == associate_id for a in (c.associate or [])))
        ]

        effective_year = year
        text = search or ""

        if search:
            m = _YEAR_RE.search(search)
            if m:
                effective_year = effective_year or m.group(1)
                text = _YEAR_RE.sub("", search).strip()

        if effective_year:
            result = [c for c in result if c.year == effective_year]

        if not text:
            return result

        t = text.lower()
        tokens = t.split()
        fields = [
            lambda c: any(tok in c.model.lower() for tok in tokens),
            lambda c: any(tok in c.make.lower() for tok in tokens),
        ]
        return ranked_matches(result, t, fields)

    def count_cars(
        self,
        status: CarStatus | None,
        search: str | None,
        year: str | None,
        archived: bool,
        associate_id: int | None = None,
    ) -> int:
        """Return the total count of cars matching the given filters."""
        return len(self.filter_cars(status, search, year, archived, associate_id))

    def get_car_documents(self, car_id: str) -> list[Document]:
        """Return documents linked to the car."""
        documents = list(self.car_documents.get(car_id, []))
        if self.document_repo is not None:
            linked = {link["document_id"] for link in self.document_repo.links if link["entity_id"] == car_id}
            documents += [d for d in self.document_repo.documents if d.id in linked and d not in documents]
        return documents

    def get_car_tires(self, car_id: str) -> list[CarTire]:
        """Return the tires of the car ordered by position."""
        car = self.get_by_id(car_id)
        return sorted(car.tires, key=lambda tire: tire.position) if car else []

    def is_us_owner(self, associate_id: int) -> bool:
        """Return True if the associate is in the US-owner set."""
        return associate_id in self.us_associate_ids

    def count_cars_for_associate(self, associate_id: int) -> int:
        """Return the number of cars whose associate list contains the given associate_id."""
        return sum(1 for c in self.cars if any(a.id == associate_id for a in (c.associate or [])))

    def get_open_contract_for_car(self, car_id: str) -> Contract | None:
        """Return a contract active today or starting in the future, or None."""
        today = datetime.now(tz=UTC).date()
        return next((c for c in self.contracts if c.car_id == car_id and c.end_date >= today), None)

    def get_active_contract_for_car(self, car_id: str) -> Contract | None:
        """Return the active contract for the car, or None."""
        today = datetime.now(tz=UTC).date()
        return next(
            (c for c in self.contracts if c.car_id == car_id and c.start_date <= today <= c.end_date),
            None,
        )

    def list_cars(
        self,
        status: CarStatus | None,
        search: str | None,
        year: str | None,
        archived: bool,
        sort_by: CarSortBy,
        sort_order: SortOrder,
        limit: int,
        offset: int,
        associate_id: int | None = None,
    ) -> list[Car]:
        """Return a paginated, sorted list of cars matching the given filters."""
        cars = self.filter_cars(status, search, year, archived, associate_id)
        reverse = sort_order == SortOrder.DESC

        def _sort_key(c):
            val = getattr(c, sort_by, "") or ""
            if sort_by == CarSortBy.YEAR:
                try:
                    return int(val)
                except (ValueError, TypeError):
                    return 0
            return val

        cars.sort(key=_sort_key, reverse=reverse)
        return cars[offset : offset + limit]
