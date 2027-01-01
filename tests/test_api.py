"""The REST API, exercised over HTTP through FastAPI's test client."""

import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    # raise_server_exceptions=False lets the 500 handler's response be asserted on
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def created(client, valid_patient) -> dict:
    return client.post("/patients", json=valid_patient).json()["data"]


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status
    body = response.json()
    assert body["data"] is None
    assert body["error"]["code"] == code
    return body["error"]


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"data": {"status": "ok"}, "error": None}


# --- POST /patients ---------------------------------------------------------------


def test_create_returns_201_and_the_record(client, valid_patient):
    response = client.post("/patients", json=valid_patient)
    assert response.status_code == 201
    body = response.json()
    assert body["error"] is None
    data = body["data"]
    assert uuid.UUID(data["patient_id"])
    assert data["phone_number"] == "4155550134"
    assert data["state"] == "CA"
    assert data["date_of_birth"] == "07/04/1990"
    assert data["preferred_language"] == "English"
    assert data["created_at"].endswith("Z")


def test_create_with_invalid_fields_returns_422_per_field(client, valid_patient):
    tomorrow = (date.today() + timedelta(days=1)).strftime("%m/%d/%Y")
    payload = {**valid_patient, "date_of_birth": tomorrow, "phone_number": "555"}
    error = assert_error(client.post("/patients", json=payload), 422, "validation_error")
    assert set(error["fields"]) == {"date_of_birth", "phone_number"}
    assert error["fields"]["date_of_birth"] == "Date of birth cannot be in the future."


def test_create_with_missing_fields_returns_422(client):
    error = assert_error(client.post("/patients", json={"first_name": "Maria"}), 422, "validation_error")
    assert error["fields"]["last_name"] == "This field is required."


def test_create_with_unknown_field_returns_422(client, valid_patient):
    error = assert_error(client.post("/patients", json={**valid_patient, "admin": True}), 422, "validation_error")
    assert error["fields"] == {"admin": "Unknown field."}


@pytest.mark.parametrize("raw", ["{not json", "[1, 2]", ""])
def test_create_with_malformed_body_returns_400(client, raw):
    response = client.post("/patients", content=raw, headers={"Content-Type": "application/json"})
    assert_error(response, 400, "malformed_request")


# --- GET /patients ----------------------------------------------------------------


def test_list_and_filters(client, valid_patient, created):
    client.post("/patients", json={**valid_patient, "last_name": "Davis", "phone_number": "2125550101",
                                   "date_of_birth": "01/02/1980"})

    assert len(client.get("/patients").json()["data"]) == 2
    assert [p["last_name"] for p in client.get("/patients?last_name=davis").json()["data"]] == ["Davis"]
    assert len(client.get("/patients", params={"phone_number": "(212) 555-0101"}).json()["data"]) == 1
    assert len(client.get("/patients", params={"date_of_birth": "01/02/1980"}).json()["data"]) == 1
    assert len(client.get("/patients", params={"date_of_birth": "1980-01-02"}).json()["data"]) == 1
    assert client.get("/patients?last_name=Nobody").json() == {"data": [], "error": None}


@pytest.mark.parametrize("params", [{"date_of_birth": "not-a-date"}, {"phone_number": "555"}])
def test_list_with_bad_filter_returns_400(client, params):
    error = assert_error(client.get("/patients", params=params), 400, "invalid_query")
    assert set(error["fields"]) == set(params)


# --- GET /patients/{id} -----------------------------------------------------------


def test_get_one(client, created):
    response = client.get(f"/patients/{created['patient_id']}")
    assert response.status_code == 200
    assert response.json()["data"] == created


def test_get_unknown_id_returns_404(client):
    assert_error(client.get(f"/patients/{uuid.uuid4()}"), 404, "not_found")


def test_get_non_uuid_returns_400(client):
    assert_error(client.get("/patients/not-a-uuid"), 400, "invalid_id")


# --- PUT /patients/{id} -----------------------------------------------------------


def test_partial_update(client, created):
    response = client.put(f"/patients/{created['patient_id']}", json={"last_name": "Davis"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["last_name"] == "Davis"
    assert data["first_name"] == created["first_name"]
    assert data["created_at"] == created["created_at"]


def test_update_with_invalid_value_returns_422(client, created):
    response = client.put(f"/patients/{created['patient_id']}", json={"zip_code": "12"})
    error = assert_error(response, 422, "validation_error")
    assert "zip_code" in error["fields"]


def test_update_cannot_clear_required_field(client, created):
    response = client.put(f"/patients/{created['patient_id']}", json={"last_name": None})
    assert_error(response, 422, "validation_error")


def test_update_unknown_id_returns_404(client):
    assert_error(client.put(f"/patients/{uuid.uuid4()}", json={"city": "Reno"}), 404, "not_found")


# --- DELETE /patients/{id} --------------------------------------------------------


def test_delete_is_soft(client, created):
    patient_id = created["patient_id"]
    response = client.delete(f"/patients/{patient_id}")
    assert response.status_code == 200
    assert response.json()["data"]["deleted_at"] is not None

    assert_error(client.get(f"/patients/{patient_id}"), 404, "not_found")
    assert_error(client.delete(f"/patients/{patient_id}"), 404, "not_found")
    assert client.get("/patients").json()["data"] == []


# --- Envelope on framework-level errors -------------------------------------------


def test_unknown_route_is_enveloped(client):
    assert_error(client.get("/nope"), 404, "not_found")


def test_wrong_method_is_enveloped(client):
    assert_error(client.patch("/patients"), 405, "method_not_allowed")


def test_unexpected_error_returns_enveloped_500(client, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("database exploded")

    monkeypatch.setattr("app.services.patients.repository.list_patients", boom)
    error = assert_error(client.get("/patients"), 500, "internal_error")
    assert "exploded" not in error["message"]  # internals are not leaked


# --- Call history and dashboard ----------------------------------------------------


def test_calls_for_patient_is_empty_before_any_call(client, created):
    response = client.get(f"/patients/{created['patient_id']}/calls")
    assert response.status_code == 200
    assert response.json() == {"data": [], "error": None}


def test_calls_for_unknown_patient_is_404(client):
    assert_error(client.get(f"/patients/{uuid.uuid4()}/calls"), 404, "not_found")


def test_dashboard_page_is_served(client):
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "Patient Registrations" in response.text
