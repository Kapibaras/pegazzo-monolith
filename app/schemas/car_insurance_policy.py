from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from app.enum.crm import DocumentExpiryStatus, InsurancePolicyOrigin
from app.schemas.types import LowerEmail, RequestUTCDatetime, Telephone

_CAMEL = ConfigDict(alias_generator=to_camel, populate_by_name=True)
_ORIGIN_DESCRIPTION = "PLATFORM (Plataforma: included by the platform) or PARTICULAR (Particular: contracted by the owner)"
_COVERAGE_DESCRIPTION = "Coverage package printed on the policy, e.g. AMPLIA or LIMITADA"
CLEARABLE_POLICY_FIELDS = frozenset({"coverage_package", "start_date", "agent_name", "agent_phone", "agent_email"})


class CarInsurancePolicyCreateSchema(BaseModel):
    """Request body for POST /management/cars/{car_id}/policies."""

    model_config = _CAMEL

    insurance_provider_id: int = Field(..., description="Insurance provider id")
    policy_number: str = Field(..., min_length=1, max_length=30)
    origin: InsurancePolicyOrigin = Field(..., description=_ORIGIN_DESCRIPTION)
    coverage_package: str | None = Field(default=None, min_length=1, max_length=50, description=_COVERAGE_DESCRIPTION)
    start_date: RequestUTCDatetime | None = Field(default=None, description="Must be before expirationDate")
    expiration_date: RequestUTCDatetime = Field(..., description="Cannot be in the past")
    agent_name: str | None = Field(default=None, min_length=1, max_length=100)
    agent_phone: Telephone | None = Field(default=None)
    agent_email: LowerEmail | None = Field(default=None)


class CarInsurancePolicyPatchSchema(BaseModel):
    """Request body for PATCH /management/cars/{car_id}/policies/{policy_id}. Only the fields sent are changed."""

    model_config = _CAMEL

    insurance_provider_id: int | None = Field(default=None, description="Insurance provider id")
    policy_number: str | None = Field(default=None, min_length=1, max_length=30)
    origin: InsurancePolicyOrigin | None = Field(default=None, description=_ORIGIN_DESCRIPTION)
    coverage_package: str | None = Field(default=None, min_length=1, max_length=50, description=_COVERAGE_DESCRIPTION)
    start_date: RequestUTCDatetime | None = Field(default=None, description="Must be before the resulting expirationDate")
    expiration_date: RequestUTCDatetime | None = Field(default=None, description="Cannot be in the past")
    agent_name: str | None = Field(default=None, min_length=1, max_length=100)
    agent_phone: Telephone | None = Field(default=None)
    agent_email: LowerEmail | None = Field(default=None)

    @model_validator(mode="after")
    def check_patch_body(self) -> "CarInsurancePolicyPatchSchema":
        """Reject an empty body and explicit nulls on fields that cannot be cleared."""
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        not_clearable = sorted(
            f for f in self.model_fields_set if getattr(self, f) is None and f not in CLEARABLE_POLICY_FIELDS
        )
        if not_clearable:
            raise ValueError(f"These fields cannot be null: {', '.join(not_clearable)}")
        return self


class PolicyInsurerSchema(BaseModel):
    """Insurance provider of a policy."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    id: int
    name: str
    email: str | None = None
    telephones: list[str] = Field(default_factory=list)


class CarInsurancePolicySchema(BaseModel):
    """An insurance policy of a car with its insurer and expiry status."""

    model_config = _CAMEL

    id: int
    insurer: PolicyInsurerSchema
    policy_number: str
    origin: InsurancePolicyOrigin
    coverage_package: str | None = None
    start_date: datetime | None = None
    expiration_date: datetime
    expiry_status: DocumentExpiryStatus | None = None
    agent_name: str | None = None
    agent_phone: str | None = None
    agent_email: str | None = None
