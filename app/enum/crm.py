from enum import StrEnum


class ImageEntityType(StrEnum):
    """Enum for image target entity types."""

    CAR_AGENCY_IMAGE = "car_agency_image"
    CAR_PHOTO = "car_photo"
    DRIVER_PHOTO = "driver_photo"


class DocumentEntityType(StrEnum):
    """Enum for document target entity types."""

    CAR = "car"
    DRIVER = "driver"
    GUARANTOR = "guarantor"
    GARAGE = "garage"


class CarStatus(StrEnum):
    """Enum for car status. ARCHIVED is set only by the archive endpoint."""

    AVAILABLE = "AVAILABLE"
    RENTED = "RENTED"
    IN_REPAIR = "IN_REPAIR"
    ARCHIVED = "ARCHIVED"


class LegalOwnerType(StrEnum):
    """Enum for the legal owner of a car: a person (name and surnames) or a company (legal name only)."""

    PERSON = "PERSON"
    COMPANY = "COMPANY"


class CarSectionStatus(StrEnum):
    """Enum for the completeness of a registration section of a car."""

    COMPLETE = "complete"
    PENDING = "pending"


class CarTransmission(StrEnum):
    """Enum for car transmission: manual, automatic and automatic CVT."""

    TM = "TM"
    TA = "TA"
    TA_CVT = "TA_CVT"


class TirePosition(StrEnum):
    """Enum for tire position: front left, front right, rear left and rear right."""

    FL = "FL"
    FR = "FR"
    RL = "RL"
    RR = "RR"


class InsurancePolicyOrigin(StrEnum):
    """Enum for who provides an insurance policy: the platform (Plataforma) or the owner (Particular)."""

    PLATFORM = "PLATFORM"
    PARTICULAR = "PARTICULAR"


class CarSortBy(StrEnum):
    """Enum for car list sort fields."""

    MAKE = "make"
    PLATE = "plate"
    STATUS = "status"
    YEAR = "year"
    CREATED_AT = "created_at"


class DriverStatus(StrEnum):
    """Enum for driver operational status."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    SUSPENDED = "SUSPENDED"
    EXPELLED = "EXPELLED"


class DocumentExpiryStatus(StrEnum):
    """Enum for document expiry status."""

    VALID = "valid"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"


class DriverSortBy(StrEnum):
    """Enum for driver list sort fields."""

    NAME = "name"
    STATUS = "status"
    CREATED_AT = "created_at"
