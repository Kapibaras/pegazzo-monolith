import datetime
import math
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from app.enum.balance import SortOrder
from app.enum.crm import (
    CarSectionStatus,
    CarSortBy,
    CarStatus,
    CarTransmission,
    DocumentExpiryStatus,
    LegalOwnerType,
    TirePosition,
)
from app.schemas.car_insurance_policy import CarInsurancePolicySchema
from app.schemas.types import RequestUTCDatetime
from app.utils.car import CAR_COLORS, canonical_car_color, legal_owner_error, normalize_agency_color

_CAMEL = ConfigDict(alias_generator=to_camel, populate_by_name=True)


def _validate_car_color(value: str) -> str:
    color = canonical_car_color(value)
    if color is None:
        raise ValueError(f"Color must be one of: {', '.join(CAR_COLORS)}")
    return color


def _validate_agency_color(value: str) -> str:
    normalized = normalize_agency_color(value)
    if not normalized:
        raise ValueError("Agency color cannot be blank")
    return normalized


CarColor = Annotated[str, AfterValidator(_validate_car_color)]
AgencyColor = Annotated[str, AfterValidator(_validate_agency_color)]

_MAX_INTEGER = 2_147_483_647
_MAX_AMOUNT = 10_000_000_000

_COLOR_DESCRIPTION = f"One of: {', '.join(CAR_COLORS)} (accents and case are ignored; the canonical value is stored)"
_AGENCY_COLOR_DESCRIPTION = "Color name used by the agency, stored with capitalized words (`gris plata` -> `Gris Plata`)"
_TRANSMISSION_DESCRIPTION = "TM (manual), TA (automatic) or TA_CVT (automatic CVT)"
_LEGAL_OWNER_TYPE_DESCRIPTION = "PERSON (name and surnames) or COMPANY (legal name only)"
_LEGAL_OWNER_NAME_DESCRIPTION = "Given name(s) of a PERSON, or the whole legal name of a COMPANY with its legal form"


class SectionDocumentSchema(BaseModel):
    """Data confirmed for one document of a section that the document itself does not hold in its fields."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    analysis_id: UUID = Field(..., description="One of analysisIds or manualAnalysisIds")
    expiry_date: RequestUTCDatetime | None = Field(
        default=None,
        description="Expiry date confirmed or typed in the form; when omitted, the one read from the document is kept",
    )


class CarIdentitySchema(BaseModel):
    """Identity section of a car: the data of its circulation card. Creates the car."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str = Field(..., min_length=1, max_length=30, description="Internal folio, computed with POST /management/cars/folio")
    make: str = Field(..., min_length=1, max_length=50)
    model: str = Field(..., min_length=1, max_length=50)
    year: str = Field(..., min_length=4, max_length=4)
    color: CarColor = Field(..., min_length=1, max_length=30, description=_COLOR_DESCRIPTION)
    vin: str = Field(..., min_length=1, max_length=17, description="Vehicle Identification Number (unique)")
    plate: str = Field(..., min_length=1, max_length=10, description="License plate (unique)")
    body_type: str = Field(..., min_length=1, max_length=30)
    engine_type: str = Field(..., min_length=1, max_length=30)
    transmission: CarTransmission = Field(..., description=_TRANSMISSION_DESCRIPTION)
    engine_serial_number: str = Field(..., min_length=1, max_length=30)
    odometer: int = Field(..., ge=0)
    doors_number: int = Field(..., ge=1)
    passengers_number: int | None = Field(default=None, ge=1, description="Optional: not every circulation card prints it")
    legal_owner_type: LegalOwnerType = Field(..., description=_LEGAL_OWNER_TYPE_DESCRIPTION)
    legal_owner_name: str = Field(..., min_length=1, max_length=150, description=_LEGAL_OWNER_NAME_DESCRIPTION)
    legal_owner_surnames: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Required for a PERSON; must be null or absent for a COMPANY",
    )
    associate_id: int = Field(..., description="Associate of the car; the folio depends on it")
    notes: str | None = Field(default=None, min_length=1, max_length=1000)
    analysis_ids: list[UUID] = Field(
        default_factory=list,
        description="Analyzed circulation card, and plates uploaded as evidence (no analysis)",
    )
    manual_analysis_ids: list[UUID] = Field(
        default_factory=list,
        description="OWNER only: a circulation card whose analysis failed or was rejected, saved with the typed data",
    )
    documents: list[SectionDocumentSchema] = Field(default_factory=list, description="Expiry date per document")

    @model_validator(mode="after")
    def check_legal_owner_fields(self) -> "CarIdentitySchema":
        """Require surnames for a person owner and reject them for a company owner."""
        message = legal_owner_error(self.legal_owner_type, self.legal_owner_surnames)
        if message:
            raise ValueError(message)
        return self

    @model_validator(mode="after")
    def check_documents(self) -> "CarIdentitySchema":
        """Accept data only for the analyses of this section, once each."""
        _check_section_documents(self.analysis_ids, self.manual_analysis_ids, self.documents)
        return self


def _check_section_documents(
    analysis_ids: list[UUID],
    manual_analysis_ids: list[UUID],
    documents: list[SectionDocumentSchema],
) -> None:
    sent = {*analysis_ids, *manual_analysis_ids}
    ids = [document.analysis_id for document in documents]
    if len(ids) != len(set(ids)) or not set(ids) <= sent:
        raise ValueError("documents must name each analysis of analysisIds or manualAnalysisIds at most once")


class CarInvoiceSectionSchema(BaseModel):
    """Invoice and financing section of a car, with its documents. Saving it again replaces its documents."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    is_financed_liquidated: bool = Field(..., description="true when the car is paid off; false while it is financed")
    financing_agency: str | None = Field(default=None, min_length=1, max_length=100)
    financing_purchase_date: datetime.date | None = Field(default=None)
    financing_term_months: int | None = Field(default=None, ge=1, le=_MAX_INTEGER)
    financing_remaining_amount: Decimal | None = Field(default=None, ge=0, lt=_MAX_AMOUNT)
    financing_contract_number: str | None = Field(default=None, min_length=1, max_length=50)
    bill_number: str = Field(..., min_length=1, max_length=30)
    unit_billing_value: float | None = Field(default=None, ge=0, lt=_MAX_AMOUNT, description="Optional at registration")
    agency_color: AgencyColor | None = Field(default=None, min_length=1, max_length=30, description=_AGENCY_COLOR_DESCRIPTION)
    analysis_ids: list[UUID] = Field(
        default_factory=list,
        description="Analyzed invoice, invoice letter, credit contract or amortization table; plates as evidence",
    )
    manual_analysis_ids: list[UUID] = Field(
        default_factory=list,
        description="OWNER only: documents whose analysis failed or was rejected, saved with the typed data",
    )
    documents: list[SectionDocumentSchema] = Field(default_factory=list, description="Expiry date per document")

    @model_validator(mode="after")
    def check_documents(self) -> "CarInvoiceSectionSchema":
        """Accept data only for the analyses of this section, once each."""
        _check_section_documents(self.analysis_ids, self.manual_analysis_ids, self.documents)
        return self


class CarTireInputSchema(BaseModel):
    """One tire of the technical section."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    position: TirePosition = Field(..., description="FL, FR, RL or RR")
    brand: str | None = Field(default=None, min_length=1, max_length=50)
    mileage_km: int | None = Field(default=None, ge=0, le=_MAX_INTEGER)
    specification: str | None = Field(default=None, min_length=1, max_length=20, description="For example 185/65 R15")


class CarTechnicalSectionSchema(BaseModel):
    """Technical section of a car: its four tires and its battery."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    tires: list[CarTireInputSchema] = Field(..., min_length=4, max_length=4, description="One tire per position")
    battery_model: str = Field(..., min_length=1, max_length=20)
    battery_serial_number: str = Field(..., min_length=1, max_length=30)
    battery_date: RequestUTCDatetime = Field(...)

    @model_validator(mode="after")
    def check_tire_positions(self) -> "CarTechnicalSectionSchema":
        """Require each tire position exactly once."""
        if {tire.position for tire in self.tires} != set(TirePosition):
            raise ValueError("tires must have each position FL, FR, RL and RR exactly once")
        return self


class CarRegistrationRequirementsSchema(BaseModel):
    """Documents of the invoice section by financing status."""

    required: dict[str, list[str]] = Field(..., description="Required document types for `liquidated` and `financed`")
    optional: dict[str, list[str]] = Field(..., description="Optional document types for `liquidated` and `financed`")


# Nullable car columns: sending an explicit null in a PATCH clears them. Any other field cannot be null.
CLEARABLE_CAR_FIELDS = frozenset(
    {
        "legal_owner_surnames",
        "financing_agency",
        "financing_purchase_date",
        "financing_term_months",
        "financing_remaining_amount",
        "financing_contract_number",
        "agency_color",
        "agency_image",
        "photos",
    },
)


class CarUpdateSchema(BaseModel):
    """Schema for partially updating a car. Every field is optional; status has its own endpoint."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # Identity
    make: str | None = Field(default=None, min_length=1, max_length=50)
    model: str | None = Field(default=None, min_length=1, max_length=50)
    year: str | None = Field(default=None, min_length=4, max_length=4)
    color: CarColor | None = Field(default=None, min_length=1, max_length=30, description=_COLOR_DESCRIPTION)
    agency_color: AgencyColor | None = Field(default=None, min_length=1, max_length=30, description=_AGENCY_COLOR_DESCRIPTION)

    # Technical
    vin: str | None = Field(default=None, min_length=1, max_length=17, description="Vehicle Identification Number (unique)")
    plate: str | None = Field(default=None, min_length=1, max_length=10, description="License plate (unique)")
    body_type: str | None = Field(default=None, min_length=1, max_length=30)
    engine_type: str | None = Field(default=None, min_length=1, max_length=30)
    transmission: CarTransmission | None = Field(default=None, description=_TRANSMISSION_DESCRIPTION)
    engine_serial_number: str | None = Field(default=None, min_length=1, max_length=30)
    odometer: int | None = Field(default=None, ge=0)
    doors_number: int | None = Field(default=None, ge=1)
    passengers_number: int | None = Field(default=None, ge=1)

    # Registry / values
    unit_billing_value: float | None = Field(default=None, ge=0)
    bill_number: str | None = Field(default=None, min_length=1, max_length=30)

    # Battery
    battery_model: str | None = Field(default=None, min_length=1, max_length=20)
    battery_serial_number: str | None = Field(default=None, min_length=1, max_length=30)
    battery_date: RequestUTCDatetime | None = Field(default=None)

    # Owner (validated against the resulting car state in the service)
    legal_owner_type: LegalOwnerType | None = Field(default=None, description=_LEGAL_OWNER_TYPE_DESCRIPTION)
    legal_owner_name: str | None = Field(default=None, min_length=1, max_length=150, description=_LEGAL_OWNER_NAME_DESCRIPTION)
    legal_owner_surnames: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Required for a PERSON; send null when changing to a COMPANY",
    )

    # Financing (validated against the resulting car state in the service)
    is_financed_liquidated: bool | None = Field(default=None)
    financing_agency: str | None = Field(default=None, min_length=1, max_length=100)
    financing_purchase_date: datetime.date | None = Field(default=None)
    financing_term_months: int | None = Field(default=None, ge=1)
    financing_remaining_amount: Decimal | None = Field(default=None, ge=0)
    financing_contract_number: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="Optional; kept as history when the car is liquidated",
    )

    # Optional
    features: Any | None = Field(default=None)
    details: Any | None = Field(default=None)

    # Associate
    associate_id: int | None = Field(default=None, description="FK to associate table")

    # Images (URLs only; the files are managed by the image upload service)
    agency_image: str | None = Field(default=None, min_length=1, max_length=512)
    photos: list[str] | None = Field(default=None)

    @model_validator(mode="after")
    def check_update_body(self) -> "CarUpdateSchema":
        """Reject an empty body and explicit nulls on fields that cannot be cleared."""
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        not_clearable = sorted(f for f in self.model_fields_set if getattr(self, f) is None and f not in CLEARABLE_CAR_FIELDS)
        if not_clearable:
            raise ValueError(f"These fields cannot be null: {', '.join(not_clearable)}")
        return self


class CarStatusUpdateSchema(BaseModel):
    """Schema for PATCH /management/cars/{car_id}/status."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    status: CarStatus = Field(
        ...,
        description="New car status: AVAILABLE, RENTED or IN_REPAIR. ARCHIVED is rejected (use the archive endpoint)",
    )


class CarListQuerySchema(BaseModel):
    """Query parameters for GET /management/cars."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    page: int = Field(default=1, ge=1, description="Page number starting at 1")
    limit: int = Field(default=10, ge=1, le=100, description="Records per page (max 100)")
    status: CarStatus | None = Field(
        default=None,
        description="Filter by status: AVAILABLE, RENTED, IN_REPAIR, ARCHIVED (ARCHIVED requires archived=true)",
    )
    search: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description=(
            "Fuzzy search over make, model and id. "
            "A 4-digit token in the text is treated as a year filter. "
            "Precedence: exact id > model > make > id prefix > id fragment; "
            "when the text looks like a folio (hyphen, parenthesis or digit) id prefix and fragment go before model."
        ),
    )
    year: str | None = Field(
        default=None,
        min_length=4,
        max_length=4,
        pattern=r"^\d{4}$",
        description="Exact year filter (e.g. 2022). Overrides any year token found in search.",
    )
    archived: bool = Field(default=False, description="If true, return only ARCHIVED cars; otherwise non-archived cars only")
    associate_id: int | None = Field(default=None, ge=1, description="Return only cars linked to this associate")
    sort_by: CarSortBy = Field(default=CarSortBy.CREATED_AT, description="Field to sort by")
    sort_order: SortOrder = Field(default=SortOrder.DESC, description="Sort direction: asc or desc")


class CarSummarySchema(BaseModel):
    """Lightweight car summary returned in the list endpoint."""

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    id: str
    make: str
    model: str
    plate: str
    status: str
    year: str
    color: str
    agency_image: str | None = None


class PaginationSchema(BaseModel):
    """Pagination metadata."""

    page: int = Field(..., ge=1)
    limit: int = Field(..., ge=1, le=100)
    total: int = Field(..., ge=0)
    total_pages: int = Field(..., ge=0)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @classmethod
    def build(cls, page: int, limit: int, total: int) -> "PaginationSchema":
        """Create a PaginationSchema computing total_pages automatically."""
        return cls(
            page=page,
            limit=limit,
            total=total,
            total_pages=0 if total == 0 else math.ceil(total / limit),
        )


class CarListResponseSchema(BaseModel):
    """Response for GET /management/cars."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    cars: list[CarSummarySchema] = Field(default_factory=list)
    pagination: PaginationSchema


class CarTireSchema(BaseModel):
    """A tire of the car."""

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    position: str
    brand: str | None = None
    mileage_km: int | None = None
    specification: str | None = None


class CarResponseSchema(BaseModel):
    """Schema for car response."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    id: str
    make: str
    model: str
    year: str
    color: str
    status: str
    vin: str
    plate: str
    body_type: str
    engine_type: str
    transmission: str
    engine_serial_number: str
    odometer: int
    doors_number: int
    passengers_number: int | None = None
    unit_billing_value: float | None = None
    bill_number: str | None = None
    battery_model: str | None = None
    battery_serial_number: str | None = None
    battery_date: Any | None = None
    legal_owner_type: LegalOwnerType
    legal_owner_name: str
    legal_owner_surnames: str | None = None
    is_financed_liquidated: bool | None = None
    financing_agency: str | None = None
    financing_purchase_date: Any | None = None
    financing_term_months: int | None = None
    financing_remaining_amount: Any | None = None
    financing_contract_number: str | None = None
    agency_color: str | None = None
    notes: str | None = None
    tires: list[CarTireSchema] = Field(default_factory=list)
    features: Any | None = None
    details: Any | None = None
    agency_image: str | None = None
    photos: Any | None = None
    archived_at: Any | None = None
    created_at: Any
    updated_at: Any


class AssociateDetailSchema(BaseModel):
    """Associate linked to the car."""

    model_config = _CAMEL

    id: int
    name: str
    surnames: str
    telephones: list[str]


class AssignedDriverSchema(BaseModel):
    """Brief driver info derived from the active contract."""

    model_config = _CAMEL

    id: str
    name: str
    surnames: str


class DocumentDetailSchema(BaseModel):
    """Document with a temporary presigned GET URL and computed expiry status."""

    model_config = _CAMEL

    id: int
    type: str
    category: str
    expiry_date: Any | None = None
    url: str
    expiry_status: DocumentExpiryStatus | None = None


class CarSectionsSchema(BaseModel):
    """Completeness of each registration section of a car."""

    identity: CarSectionStatus = Field(..., description="complete when the circulation card is saved")
    invoice: CarSectionStatus = Field(..., description="pending until the invoice section exists (PGZ-211)")
    policies: CarSectionStatus = Field(..., description="complete with at least one insurance policy")
    technical: CarSectionStatus = Field(..., description="pending until the technical section exists (PGZ-211)")
    photos: CarSectionStatus = Field(..., description="complete with an agency image or at least one photo")


class CarDetailResponseSchema(BaseModel):
    """Full car detail response."""

    model_config = _CAMEL

    id: str
    make: str
    model: str
    year: str
    color: str
    status: str
    vin: str
    plate: str
    body_type: str
    engine_type: str
    transmission: str
    engine_serial_number: str
    odometer: int
    doors_number: int
    passengers_number: int | None = None
    unit_billing_value: float | None = None
    bill_number: str | None = None
    battery_model: str | None = None
    battery_serial_number: str | None = None
    battery_date: Any | None = None
    legal_owner_type: LegalOwnerType
    legal_owner_name: str
    legal_owner_surnames: str | None = None
    is_financed_liquidated: bool | None = None
    financing_agency: str | None = None
    financing_purchase_date: Any | None = None
    financing_term_months: int | None = None
    financing_remaining_amount: Any | None = None
    financing_contract_number: str | None = None
    agency_color: str | None = None
    notes: str | None = None
    tires: list[CarTireSchema] = Field(default_factory=list)
    features: Any | None = None
    details: Any | None = None
    agency_image: str | None = None
    photos: list[str] | None = None
    archived_at: Any | None = None
    created_at: Any
    updated_at: Any
    policies: list[CarInsurancePolicySchema] = Field(default_factory=list)
    associate: AssociateDetailSchema | None = None
    documents: list[DocumentDetailSchema] = Field(default_factory=list)
    assigned_driver: AssignedDriverSchema | None = None
    sections: CarSectionsSchema
