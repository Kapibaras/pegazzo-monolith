from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.enum.crm import CarTransmission


class CarFolioRequestSchema(BaseModel):
    """Request body for the folio computation endpoint."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    associate_id: int = Field(..., description="Associate who funded the car")
    legal_owner_is_pegazzo: bool = Field(..., description="True if Pegazzo is the legal owner")
    make: str = Field(..., max_length=50)
    model: str = Field(..., max_length=50)
    transmission: CarTransmission = Field(..., description="TM, TA or TA_CVT; the folio uses (TA) for both TA and TA_CVT")


class CarFolioResponseSchema(BaseModel):
    """Response body for the folio computation endpoint."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    folio: str
