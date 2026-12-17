from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.schemas.types import LowerEmail, Telephone


class InsuranceListQuerySchema(BaseModel):
    """Query parameters for GET /management/cars/insurance."""

    search: str | None = Field(default=None, description="Filter by name")


class InsuranceSchema(BaseModel):
    """Schema for creating an insurance provider."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: str = Field(..., min_length=1, max_length=50, description="Unique ignoring case")
    email: LowerEmail | None = Field(default=None)
    telephones: list[Telephone] | None = Field(default=None)


class InsurancePatchSchema(BaseModel):
    """Schema for partially updating an insurance provider."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: str | None = Field(default=None, min_length=1, max_length=50, description="Unique ignoring case")
    email: LowerEmail | None = Field(default=None, description="Send null to remove it")
    telephones: list[Telephone] | None = Field(default=None)


class InsuranceResponseSchema(BaseModel):
    """Schema for insurance provider response."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    id: int
    name: str
    email: str | None = None
    telephones: list[str] | None = None
    car_count: int = Field(0, description="Number of cars with at least one policy of this provider")
