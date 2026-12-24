from fastapi import status

from app.errors import PegazzoException

# NOTE: AssociateNotFoundException, InsuranceProviderNotFoundException, and CarModelNotFoundException
# duplicate classes from their canonical modules but use HTTP 400 (Bad Request) instead of 404.
# They represent FK validation errors during car creation ("the referenced entity doesn't exist"),
# not direct resource lookups. Keep them separate until the team decides to unify.


class CarNotFoundException(PegazzoException):
    """Exception raised when a car is not found."""

    def __init__(self, car_id: str):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Car with id '{car_id}' was not found",
        )


class CarIdAlreadyExistsException(PegazzoException):
    """Exception raised when a car id already exists."""

    def __init__(self, car_id: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A car with id '{car_id}' already exists",
        )


class CarVinAlreadyExistsException(PegazzoException):
    """Exception raised when a car VIN already exists."""

    def __init__(self, vin: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A car with VIN '{vin}' already exists",
        )


class CarPlateAlreadyExistsException(PegazzoException):
    """Exception raised when a car plate already exists."""

    def __init__(self, plate: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A car with plate '{plate}' already exists",
        )


class PolicyExpirationDateInPastException(PegazzoException):
    """Exception raised when the policy expiration date is in the past."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Policy expiration date must not be in the past",
        )


class InsuranceProviderNotFoundException(PegazzoException):
    """Exception raised when the insurance provider does not exist."""

    def __init__(self, insurance_provider_id: int):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Insurance provider with id '{insurance_provider_id}' was not found",
        )


class AssociateNotFoundException(PegazzoException):
    """Exception raised when the associate does not exist."""

    def __init__(self, associate_id: int):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Associate with id '{associate_id}' was not found",
        )


class CarModelNotFoundException(PegazzoException):
    """Exception raised when the (make, model) pair is not found in the CarModel catalog."""

    def __init__(self, make: str, model: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Make/model combination '{make} {model}' is not registered in the catalog. Register it first before computing a folio.",
        )


class CarHasActiveAssignmentException(PegazzoException):
    """Exception raised when archiving a car that has an active or upcoming contract."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot archive a car with an active or upcoming assignment",
        )


class CarArchivedException(PegazzoException):
    """Exception raised when changing the status or the policies of an archived car."""

    def __init__(self, car_id: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Car '{car_id}' is archived; unarchive it first",
            code="car_archived",
        )


class CarAlreadyArchivedException(PegazzoException):
    """Exception raised when archiving a car that is already archived."""

    def __init__(self, car_id: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Car with id '{car_id}' is already archived",
        )


class CarNotArchivedException(PegazzoException):
    """Exception raised when unarchiving a car that is not archived."""

    def __init__(self, car_id: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Car with id '{car_id}' is not archived",
        )


class CarMustBeArchivedException(PegazzoException):
    """Exception raised when deleting a car that has not been archived first."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Car must be archived before deletion",
        )


class CarFinancingDataRequiredException(PegazzoException):
    """Exception raised when a car ends up not liquidated without its financing details."""

    def __init__(self, missing: list[str]):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Required when isFinancedLiquidated is false: {', '.join(missing)}",
        )


class CarLegalOwnerInvalidException(PegazzoException):
    """Exception raised when a car ends up with surnames that do not fit its legal owner type."""

    def __init__(self, detail: str):
        super().__init__(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail, code="legal_owner_invalid")


class CarStatusNotAssignableException(PegazzoException):
    """Exception raised when the status endpoint receives ARCHIVED, which only the archive endpoint sets."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status ARCHIVED cannot be set through this endpoint; use the archive endpoint",
            code="car_status_not_assignable",
        )
