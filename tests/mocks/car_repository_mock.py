import re
from datetime import UTC, datetime

from app.enum.balance import SortOrder
from app.enum.crm import CarSortBy, CarStatus
from app.models.car import Associate, Car, Insurance
from app.models.contract import Contract
from app.models.document import Document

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

    def get_by_id(self, car_id: str) -> Car | None:
        """Return the car with the given ID, or None."""
        return next((c for c in self.cars if c.id == car_id), None)

    def get_by_vin(self, vin: str, exclude_id: str | None = None) -> Car | None:
        """Return the car with the given VIN, or None."""
        return next((c for c in self.cars if c.vin == vin and c.id != exclude_id), None)

    def get_by_plate(self, plate: str, exclude_id: str | None = None) -> Car | None:
        """Return the car with the given plate, or None."""
        return next((c for c in self.cars if c.plate == plate and c.id != exclude_id), None)

    def update_car(self, car: Car) -> Car:
        """Return the car; the in-memory object is already updated."""
        return car

    def set_archived(self, car: Car, archived_at: datetime | None) -> Car:
        """Set or clear the archived_at marker."""
        car.archived_at = archived_at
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

    def create_car(self, car: Car, _associate: Associate | None) -> Car:
        """Append the car to the in-memory list and return it."""
        self.cars.append(car)
        return car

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
            and not (archived and c.archived_at is None)
            and not (not archived and c.archived_at is not None)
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

        for id_match in (
            lambda car_id: car_id == t,
            lambda car_id: car_id.startswith(t),
            lambda car_id: t in car_id,
        ):
            id_matches = [c for c in result if id_match(c.id.lower())]
            if id_matches:
                return id_matches

        model_matches = [c for c in result if any(tok in c.model.lower() for tok in tokens)]
        if model_matches:
            return model_matches

        return [c for c in result if any(tok in c.make.lower() for tok in tokens)]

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
        return self.car_documents.get(car_id, [])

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
