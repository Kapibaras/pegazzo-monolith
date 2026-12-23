"""Tests for PGZ-207: legal owner type (person or company) on car create, update and detail."""

import pytest

from tests.unit.routers.test_car_identity_router import identity_body
from tests.unit.routers.test_car_router import seed_car

ENDPOINT = "/pegazzo/management/cars"
COMPANY_OWNER = {
    "legalOwnerType": "COMPANY",
    "legalOwnerName": "Transportes del Norte S.A. de C.V.",
    "legalOwnerSurnames": None,
}

pytestmark = pytest.mark.usefixtures("promotion_storage")


@pytest.fixture
def person_car(authorized_client):
    return seed_car(authorized_client)


def _create(client, drop: tuple[str, ...] = (), **overrides):
    body = {key: value for key, value in identity_body(client, **overrides).items() if key not in drop}
    return client.post(ENDPOINT, json=body)


class TestCreateCarLegalOwner:
    """POST /management/cars with each legal owner type."""

    def test_person_owner_has_name_and_surnames(self, authorized_client):
        response = _create(authorized_client)

        assert response.status_code == 201
        data = response.json()
        assert data["legalOwnerType"] == "PERSON"
        assert data["legalOwnerSurnames"] == "García López"

    def test_company_owner_has_a_legal_name_and_no_surnames(self, authorized_client):
        response = _create(authorized_client, **COMPANY_OWNER)

        assert response.status_code == 201
        data = response.json()
        assert data["legalOwnerType"] == "COMPANY"
        assert data["legalOwnerName"] == COMPANY_OWNER["legalOwnerName"]
        assert data["legalOwnerSurnames"] is None

    def test_company_owner_without_the_surnames_key(self, authorized_client):
        assert _create(authorized_client, drop=("legalOwnerSurnames",), **COMPANY_OWNER).status_code == 201

    def test_company_owner_with_surnames_is_rejected(self, authorized_client):
        response = _create(authorized_client, **{**COMPANY_OWNER, "legalOwnerSurnames": "S.A. de C.V."})

        assert response.status_code == 422
        assert "legalOwnerSurnames must be null when legalOwnerType is COMPANY" in response.text

    def test_person_owner_without_surnames_is_rejected(self, authorized_client):
        response = _create(authorized_client, drop=("legalOwnerSurnames",))

        assert response.status_code == 422
        assert "legalOwnerSurnames is required when legalOwnerType is PERSON" in response.text

    def test_unknown_owner_type_is_rejected(self, authorized_client):
        response = _create(authorized_client, legalOwnerType="TRUST")

        assert response.status_code == 422

    @pytest.mark.parametrize(("length", "status_code"), [(150, 201), (151, 422)])
    def test_legal_name_length(self, authorized_client, length, status_code):
        assert _create(authorized_client, **{**COMPANY_OWNER, "legalOwnerName": "A" * length}).status_code == status_code


class TestUpdateCarLegalOwner:
    """PATCH /management/cars/{car_id} validates the resulting legal owner."""

    def test_person_to_company_clearing_the_surnames(self, authorized_client, person_car):
        response = authorized_client.patch(f"{ENDPOINT}/{person_car}", json=COMPANY_OWNER)

        assert response.status_code == 200
        data = authorized_client.get(f"{ENDPOINT}/{person_car}").json()
        assert data["legalOwnerType"] == "COMPANY"
        assert data["legalOwnerName"] == COMPANY_OWNER["legalOwnerName"]
        assert data["legalOwnerSurnames"] is None

    def test_person_to_company_keeping_the_surnames_is_rejected(self, authorized_client, person_car):
        response = authorized_client.patch(f"{ENDPOINT}/{person_car}", json={"legalOwnerType": "COMPANY"})

        assert response.status_code == 422
        assert response.json() == {
            "detail": "legalOwnerSurnames must be null when legalOwnerType is COMPANY",
            "code": "legal_owner_invalid",
        }

    def test_company_to_person_requires_surnames(self, authorized_client):
        car_id = seed_car(authorized_client, COMPANY_OWNER)

        rejected = authorized_client.patch(f"{ENDPOINT}/{car_id}", json={"legalOwnerType": "PERSON"})
        accepted = authorized_client.patch(
            f"{ENDPOINT}/{car_id}",
            json={"legalOwnerType": "PERSON", "legalOwnerName": "Juan", "legalOwnerSurnames": "García López"},
        )

        assert rejected.status_code == 422
        assert rejected.json()["code"] == "legal_owner_invalid"
        assert accepted.status_code == 200

    def test_company_to_person_without_the_given_name_is_rejected(self, authorized_client):
        car_id = seed_car(authorized_client, COMPANY_OWNER)

        response = authorized_client.patch(
            f"{ENDPOINT}/{car_id}",
            json={"legalOwnerType": "PERSON", "legalOwnerSurnames": "García"},
        )

        assert response.status_code == 422
        assert response.json() == {
            "detail": "legalOwnerName is required when legalOwnerType changes",
            "code": "legal_owner_invalid",
        }
        assert authorized_client.get(f"{ENDPOINT}/{car_id}").json()["legalOwnerType"] == "COMPANY"

    def test_person_to_company_without_the_legal_name_is_rejected(self, authorized_client, person_car):
        response = authorized_client.patch(
            f"{ENDPOINT}/{person_car}",
            json={"legalOwnerType": "COMPANY", "legalOwnerSurnames": None},
        )

        assert response.status_code == 422
        assert response.json()["code"] == "legal_owner_invalid"

    def test_same_type_does_not_require_the_name(self, authorized_client, person_car):
        response = authorized_client.patch(f"{ENDPOINT}/{person_car}", json={"legalOwnerType": "PERSON"})

        assert response.status_code == 200

    def test_clearing_the_surnames_of_a_person_is_rejected(self, authorized_client, person_car):
        response = authorized_client.patch(f"{ENDPOINT}/{person_car}", json={"legalOwnerSurnames": None})

        assert response.status_code == 422
        assert response.json()["code"] == "legal_owner_invalid"

    def test_detail_reports_the_owner_type(self, authorized_client, person_car):
        data = authorized_client.get(f"{ENDPOINT}/{person_car}").json()

        assert data["legalOwnerType"] == "PERSON"
