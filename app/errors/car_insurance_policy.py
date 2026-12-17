from fastapi import status

from app.errors import PegazzoException


class CarInsurancePolicyNotFoundException(PegazzoException):
    """Exception raised when a policy is not found or does not belong to the car."""

    def __init__(self, policy_id: int):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Insurance policy with id '{policy_id}' was not found",
        )


class CarPolicyLimitReachedException(PegazzoException):
    """Exception raised when the car already has the maximum number of insurance policies."""

    def __init__(self, car_id: str, limit: int):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Car '{car_id}' already has {limit} insurance policies. Remove one before adding another",
            code="car_policy_limit_reached",
        )


class PolicyStartNotBeforeExpirationException(PegazzoException):
    """Exception raised when the policy start date is not before its expiration date."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Policy start date must be before its expiration date",
            code="policy_start_not_before_expiration",
        )
