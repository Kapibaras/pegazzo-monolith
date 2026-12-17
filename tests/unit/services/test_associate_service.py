import pytest

from app.enum.auth import Role
from app.schemas.associate import AssociateResponseSchema, AssociateSummarySchema
from app.services.associate import AssociateService
from tests.mocks.associate_repository_mock import AssociateRepositoryMock


class TestAssociateListSchema:
    """Schema of the associate list per role."""

    def test_owner_gets_the_full_schema(self):
        associates = AssociateService(AssociateRepositoryMock()).list_all(user_role="propietario")

        assert associates
        assert all(type(associate) is AssociateResponseSchema for associate in associates)

    @pytest.mark.parametrize("role", [Role.ADMIN, Role.EMPLOYEE, "administrador", "empleado", "auditor"])
    def test_any_other_role_gets_the_summary(self, role):
        associates = AssociateService(AssociateRepositoryMock()).list_all(user_role=role)

        assert associates
        assert all(type(associate) is AssociateSummarySchema for associate in associates)
        assert all("car_count" not in associate.model_dump() for associate in associates)
