import pytest


class TestInsuranceRouter:
    """Tests for /pegazzo/management/cars/insurance endpoints."""

    # --- POST ---

    def test_create_insurance_success(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/cars/insurance",
            json={"name": "Qualitas", "telephones": ["+521112223333"]},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "Qualitas"
        assert data["telephones"] == ["+521112223333"]
        assert "id" in data

    def test_create_insurance_without_telephones(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/cars/insurance",
            json={"name": "HDI Seguros"},
        )
        assert response.status_code == 201
        assert response.json()["name"] == "HDI Seguros"

    def test_create_insurance_duplicate_name(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/cars/insurance",
            json={"name": "AXA Seguros"},
        )
        assert response.status_code == 400
        assert "AXA Seguros" in response.json()["detail"]

    def test_create_insurance_with_email_and_formatted_telephones(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/cars/insurance",
            json={"name": "HDI", "email": " Contacto@HDI.com.mx ", "telephones": [" +52 (55) 1234-5678 ", "800 123 4567"]},
        )

        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "contacto@hdi.com.mx"
        assert data["telephones"] == ["+52 (55) 1234-5678", "800 123 4567"]
        assert data["carCount"] == 0

    @pytest.mark.parametrize("email", ["not-an-email", "a@", "@b.com"])
    def test_create_insurance_invalid_email(self, authorized_client, email):
        response = authorized_client.post("/pegazzo/management/cars/insurance", json={"name": "HDI", "email": email})

        assert response.status_code == 422

    @pytest.mark.parametrize("telephone", ["55-12", "phone 5512345678", "+52 55 1234 5678 9012 34", "", "52+5512345678"])
    def test_create_insurance_invalid_telephone(self, authorized_client, telephone):
        response = authorized_client.post(
            "/pegazzo/management/cars/insurance",
            json={"name": "HDI", "telephones": [telephone]},
        )

        assert response.status_code == 422

    def test_create_insurance_duplicate_name_ignoring_case(self, authorized_client):
        response = authorized_client.post("/pegazzo/management/cars/insurance", json={"name": "axa SEGUROS"})

        assert response.status_code == 400
        assert "axa SEGUROS" in response.json()["detail"]

    def test_create_insurance_name_race_is_a_duplicate(self, authorized_client):
        authorized_client.insurance_repo.integrity_error = True

        response = authorized_client.post("/pegazzo/management/cars/insurance", json={"name": "Qualitas"})

        assert response.status_code == 400
        assert "Qualitas" in response.json()["detail"]

    def test_create_insurance_unauthenticated(self, client):
        response = client.post(
            "/pegazzo/management/cars/insurance",
            json={"name": "Nueva"},
        )
        assert response.status_code == 401

    def test_create_insurance_missing_name(self, authorized_client):
        response = authorized_client.post(
            "/pegazzo/management/cars/insurance",
            json={"telephones": ["+521234567890"]},
        )
        assert response.status_code == 422

    # --- GET ---

    def test_list_insurances(self, authorized_client):
        response = authorized_client.get("/pegazzo/management/cars/insurance")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 2

    def test_list_counts_distinct_cars_with_policies(self, authorized_client):
        authorized_client.insurance_repo.policy_cars[1] = {"CAR-1", "CAR-2"}

        response = authorized_client.get("/pegazzo/management/cars/insurance")

        counts = {item["name"]: item["carCount"] for item in response.json()}
        assert counts == {"AXA Seguros": 2, "GNP Seguros": 0}

    def test_list_insurance_with_search(self, authorized_client):
        response = authorized_client.get("/pegazzo/management/cars/insurance?search=AXA")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["name"] == "AXA Seguros"

    def test_list_insurances_search_no_match(self, authorized_client):
        response = authorized_client.get("/pegazzo/management/cars/insurance?search=INEXISTENTE")
        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.parametrize("query", ["serch=AXA", "insurance?search=AXA"])
    def test_list_insurances_rejects_unknown_query_params(self, authorized_client, query):
        response = authorized_client.get(f"/pegazzo/management/cars/insurance?{query}")
        assert response.status_code == 422

    def test_list_insurances_unauthenticated(self, client):
        response = client.get("/pegazzo/management/cars/insurance")
        assert response.status_code == 401

    # --- PATCH ---

    def test_update_insurance_name(self, authorized_client):
        response = authorized_client.patch(
            "/pegazzo/management/cars/insurance/1",
            json={"name": "AXA Seguros MX"},
        )
        assert response.status_code == 200
        assert response.json()["name"] == "AXA Seguros MX"

    def test_update_insurance_telephones(self, authorized_client):
        response = authorized_client.patch(
            "/pegazzo/management/cars/insurance/1",
            json={"telephones": ["+529991112222"]},
        )
        assert response.status_code == 200
        assert response.json()["telephones"] == ["+529991112222"]

    def test_update_insurance_email_and_remove_it(self, authorized_client):
        url = "/pegazzo/management/cars/insurance/1"
        assert authorized_client.patch(url, json={"email": "Siniestros@AXA.mx"}).json()["email"] == "siniestros@axa.mx"

        response = authorized_client.patch(url, json={"email": None})

        assert response.status_code == 200
        assert response.json()["email"] is None
        assert response.json()["name"] == "AXA Seguros"

    def test_update_insurance_case_of_its_own_name(self, authorized_client):
        authorized_client.insurance_repo.policy_cars[1] = {"CAR-1"}

        response = authorized_client.patch("/pegazzo/management/cars/insurance/1", json={"name": "AXA SEGUROS"})

        assert response.status_code == 200
        assert response.json()["name"] == "AXA SEGUROS"
        assert response.json()["carCount"] == 1

    def test_update_insurance_name_race_is_a_duplicate(self, authorized_client):
        authorized_client.insurance_repo.integrity_error = True

        response = authorized_client.patch("/pegazzo/management/cars/insurance/1", json={"name": "Qualitas"})

        assert response.status_code == 400

    def test_update_insurance_invalid_telephone(self, authorized_client):
        response = authorized_client.patch("/pegazzo/management/cars/insurance/1", json={"telephones": ["abc"]})

        assert response.status_code == 422

    def test_update_insurance_not_found(self, authorized_client):
        response = authorized_client.patch(
            "/pegazzo/management/cars/insurance/9999",
            json={"name": "X"},
        )
        assert response.status_code == 404
        assert "9999" in response.json()["detail"]

    def test_update_insurance_duplicate_name(self, authorized_client):
        response = authorized_client.patch(
            "/pegazzo/management/cars/insurance/1",
            json={"name": "gnp seguros"},
        )
        assert response.status_code == 400
        assert "gnp seguros" in response.json()["detail"]

    def test_update_insurance_unauthenticated(self, client):
        response = client.patch("/pegazzo/management/cars/insurance/1", json={"name": "X"})
        assert response.status_code == 401

    # --- DELETE ---

    def test_delete_insurance_success(self, authorized_client):
        response = authorized_client.delete("/pegazzo/management/cars/insurance/2")
        assert response.status_code == 200
        assert "deleted" in response.json()["message"].lower()

    def test_delete_insurance_not_found(self, authorized_client):
        response = authorized_client.delete("/pegazzo/management/cars/insurance/9999")
        assert response.status_code == 404

    def test_delete_insurance_in_use(self, authorized_client):
        authorized_client.insurance_repo.policy_cars[1] = {"CAR-1"}
        response = authorized_client.delete("/pegazzo/management/cars/insurance/1")
        assert response.status_code == 400
        assert response.json()["code"] == "insurance_in_use"
        assert "policies use it" in response.json()["detail"]

    def test_delete_insurance_unauthenticated(self, client):
        response = client.delete("/pegazzo/management/cars/insurance/1")
        assert response.status_code == 401
