"""The voice webhook, driven with payloads shaped like the ones Vapi sends."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import calls as call_service

SECRET = {"X-Vapi-Secret": "test-secret"}


@pytest.fixture
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def tool_call(name: str, arguments, call_id: str = "call-1", tool_call_id: str = "tc-1") -> dict:
    return {
        "message": {
            "type": "tool-calls",
            "call": {"id": call_id, "customer": {"number": "+14155550134"}},
            "toolCallList": [
                {"id": tool_call_id, "type": "function", "function": {"name": name, "arguments": arguments}}
            ],
        }
    }


def run(client, name: str, arguments, **kwargs) -> str:
    response = client.post("/vapi/webhook", json=tool_call(name, arguments, **kwargs), headers=SECRET)
    assert response.status_code == 200
    (result,) = response.json()["results"]
    assert result["toolCallId"] == kwargs.get("tool_call_id", "tc-1")
    assert "\n" not in result["result"]
    return result["result"]


def patients(client) -> list[dict]:
    return client.get("/patients").json()["data"]


# --- Authentication ---------------------------------------------------------------


@pytest.mark.parametrize("headers", [{}, {"X-Vapi-Secret": "wrong"}, {"Authorization": "Bearer wrong"}])
def test_rejects_missing_or_wrong_secret(client, headers):
    response = client.post("/vapi/webhook", json=tool_call("lookup_patient", {}), headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_accepts_bearer_token(client):
    response = client.post(
        "/vapi/webhook", json={"message": {"type": "status-update"}},
        headers={"Authorization": "Bearer test-secret"},
    )
    assert response.status_code == 200


# --- lookup_patient ---------------------------------------------------------------


def test_lookup_with_no_record(client):
    assert run(client, "lookup_patient", {"phone_number": "415-555-0134"}).startswith("NO EXISTING RECORD")


def test_lookup_finds_existing_patient(client, valid_patient):
    created = client.post("/patients", json=valid_patient).json()["data"]
    result = run(client, "lookup_patient", {"phone_number": "+1 (415) 555-0134"})
    assert result.startswith("EXISTING RECORD FOUND for Maria O'Neil-Garcia")
    assert created["patient_id"] in result


def test_lookup_with_short_number(client):
    assert "received 3 digits" in run(client, "lookup_patient", {"phone_number": "555"})


# --- validate_patient -------------------------------------------------------------


def test_validate_reports_only_the_bad_and_missing_fields(client, valid_patient):
    result = run(client, "validate_patient", {**valid_patient, "date_of_birth": "01/01/2090", "zip_code": ""})
    assert result.startswith("NOT VALID YET")
    assert "date of birth: Date of birth cannot be in the future." in result
    assert "zip code: still needed." in result
    assert "first name" not in result
    assert patients(client) == []  # nothing is saved by validating


def test_validate_passes_and_ignores_blank_optionals(client, valid_patient):
    result = run(client, "validate_patient", {**valid_patient, "email": "", "insurance_provider": None})
    assert result.startswith("ALL VALID")


# --- save_patient -----------------------------------------------------------------


def test_save_creates_patient_and_links_the_call(client, session, valid_patient):
    result = run(client, "save_patient", valid_patient)
    assert result.startswith("SAVED. Maria O'Neil-Garcia is registered.")

    (patient,) = patients(client)
    assert patient["phone_number"] == "4155550134"
    call = call_service.get_call(session, "call-1")
    assert call.patient_id == patient["patient_id"]
    assert call.outcome == "registered"
    assert call.caller_number == "+14155550134"


def test_save_accepts_arguments_as_a_json_string(client, valid_patient):
    import json

    assert run(client, "save_patient", json.dumps(valid_patient)).startswith("SAVED")


def test_save_with_invalid_data_saves_nothing(client, valid_patient):
    result = run(client, "save_patient", {**valid_patient, "phone_number": "555"})
    assert result.startswith("NOT SAVED")
    assert "phone number" in result
    assert patients(client) == []


def test_repeated_save_in_one_call_does_not_duplicate(client, valid_patient):
    run(client, "save_patient", valid_patient)
    result = run(client, "save_patient", {**valid_patient, "last_name": "Davis"}, tool_call_id="tc-2")
    assert result.startswith("SAVED")
    (patient,) = patients(client)
    assert patient["last_name"] == "Davis"


def test_save_with_patient_id_updates_only_changed_fields(client, session, valid_patient):
    created = client.post("/patients", json=valid_patient).json()["data"]
    result = run(
        client, "save_patient",
        {"patient_id": created["patient_id"], "address_line_1": "99 New Road", "city": ""},
        call_id="call-2",
    )
    assert "is updated" in result
    (patient,) = patients(client)
    assert patient["address_line_1"] == "99 New Road"
    assert patient["city"] == "San Francisco"
    assert call_service.get_call(session, "call-2").outcome == "updated"


def test_save_with_unknown_patient_id_explains_what_to_do(client, valid_patient):
    result = run(client, "save_patient", {"patient_id": "does-not-exist", "city": "Reno"})
    assert result.startswith("NOT SAVED. That patient_id does not exist.")


def test_database_failure_is_spoken_not_silent(client, valid_patient, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr("app.services.patients.repository.save", boom)
    result = run(client, "save_patient", valid_patient)
    assert result.startswith("NOT SAVED. A system error occurred.")
    assert "disk full" not in result


def test_unknown_tool_still_returns_a_result(client):
    assert "Unknown tool" in run(client, "order_pizza", {})


def test_multiple_tool_calls_in_one_message(client, valid_patient):
    payload = tool_call("lookup_patient", {"phone_number": "4155550134"})
    payload["message"]["toolCallList"].append(
        {"id": "tc-2", "type": "function", "function": {"name": "validate_patient", "arguments": valid_patient}}
    )
    results = client.post("/vapi/webhook", json=payload, headers=SECRET).json()["results"]
    assert [r["toolCallId"] for r in results] == ["tc-1", "tc-2"]


# --- end-of-call-report -----------------------------------------------------------


def end_of_call(call_id: str) -> dict:
    return {
        "message": {
            "type": "end-of-call-report",
            "call": {"id": call_id},
            "customer": {"number": "+14155550134"},
            "endedReason": "customer-ended-call",
            "startedAt": "2027-01-01T10:00:00.000Z",
            "endedAt": "2027-01-01T10:03:00.000Z",
            "artifact": {"transcript": "AI: Hello.\nUser: Hi."},
            "analysis": {"summary": "Caller hung up early."},
        }
    }


def test_dropped_call_is_logged_as_abandoned(client, session):
    response = client.post("/vapi/webhook", json=end_of_call("call-9"), headers=SECRET)
    assert response.status_code == 200
    call = call_service.get_call(session, "call-9")
    assert call.outcome == "abandoned"
    assert call.patient_id is None
    assert call.transcript == "AI: Hello.\nUser: Hi."
    assert call.ended_reason == "customer-ended-call"
    assert call.started_at is not None
    assert patients(client) == []


def test_end_of_call_keeps_the_outcome_of_a_completed_registration(client, session, valid_patient):
    run(client, "save_patient", valid_patient, call_id="call-3")
    client.post("/vapi/webhook", json=end_of_call("call-3"), headers=SECRET)
    call = call_service.get_call(session, "call-3")
    assert call.outcome == "registered"
    assert call.summary == "Caller hung up early."
    assert call.patient_id is not None


def test_other_message_types_are_acknowledged(client):
    response = client.post("/vapi/webhook", json={"message": {"type": "status-update"}}, headers=SECRET)
    assert response.json() == {"data": {"received": "status-update"}, "error": None}


def test_call_transcript_is_listed_under_the_patient(client, valid_patient):
    run(client, "save_patient", valid_patient, call_id="call-4")
    client.post("/vapi/webhook", json=end_of_call("call-4"), headers=SECRET)
    (patient,) = patients(client)
    (call,) = client.get(f"/patients/{patient['patient_id']}/calls").json()["data"]
    assert call["call_id"] == "call-4"
    assert call["outcome"] == "registered"
    assert call["transcript"]
