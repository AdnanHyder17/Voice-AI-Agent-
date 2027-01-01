"""The tools the voice agent can call, and what each one does on the server.

Two things live here, side by side so they cannot drift apart:

* TOOL_DEFINITIONS - the schemas sent to the voice platform, which tell the LLM
  what each tool is for and what arguments it takes.
* The handlers    - what runs when the LLM calls one.

Every handler returns a single-line string that is handed straight back to the
LLM. They are phrased as instructions-plus-facts ("NOT SAVED. Ask the caller
to correct: ...") so the model knows both what happened and what to do next.
Handlers never raise: a failure is returned as a sentence, because an
exception would leave the caller listening to silence.
"""

import json
import logging
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.schemas import (
    PatientCreate,
    PatientUpdate,
    field_errors,
    normalise_phone,
)
from app.services import calls as call_service
from app.services import patients as patient_service

logger = logging.getLogger("app.voice")

PATIENT_FIELDS = tuple(PatientCreate.model_fields)

SYSTEM_ERROR = (
    "NOT SAVED. A system error occurred. Apologise, and tell the caller their "
    "information could not be saved right now."
)

# --- Tool schemas (sent to the voice platform) ---------------------------------------

_PATIENT_PROPERTIES = {
    "first_name": {"type": "string", "description": "Legal first name, correctly spelled."},
    "last_name": {"type": "string", "description": "Legal last name, correctly spelled."},
    "date_of_birth": {"type": "string", "description": "Date of birth as MM/DD/YYYY."},
    "sex": {
        "type": "string",
        "enum": ["Male", "Female", "Other", "Decline to Answer"],
        "description": "Sex as stated by the caller.",
    },
    "phone_number": {"type": "string", "description": "10-digit U.S. phone number, digits only."},
    "email": {"type": "string", "description": "Email address, e.g. name@example.com."},
    "address_line_1": {"type": "string", "description": "Street address, e.g. 123 Main Street."},
    "address_line_2": {"type": "string", "description": "Apartment, suite or unit, if any."},
    "city": {"type": "string", "description": "City."},
    "state": {"type": "string", "description": "Two-letter U.S. state abbreviation, e.g. TX."},
    "zip_code": {"type": "string", "description": "5-digit ZIP code, or ZIP+4 as 12345-6789."},
    "insurance_provider": {"type": "string", "description": "Insurance company name."},
    "insurance_member_id": {"type": "string", "description": "Insurance member or subscriber ID."},
    "preferred_language": {"type": "string", "description": "Preferred language, e.g. English or Spanish."},
    "emergency_contact_name": {"type": "string", "description": "Emergency contact's full name."},
    "emergency_contact_phone": {"type": "string", "description": "Emergency contact's 10-digit U.S. phone number."},
}

_PATIENT_ID_PROPERTY = {
    "patient_id": {
        "type": "string",
        "description": "Only when updating an existing record: the patient_id returned by "
        "lookup_patient. Omit it for a new patient.",
    }
}

TOOL_DEFINITIONS = [
    {
        "name": "lookup_patient",
        "description": "Check whether a patient record already exists for a phone number. "
        "Call this once, as soon as the caller has given their phone number.",
        "parameters": {
            "type": "object",
            "properties": {
                "phone_number": {"type": "string", "description": "The caller's 10-digit phone number."}
            },
            "required": ["phone_number"],
        },
    },
    {
        "name": "validate_patient",
        "description": "Check the collected information against the registration rules without "
        "saving anything. Call this before reading the information back to the caller. "
        "Send every field collected so far.",
        "parameters": {
            "type": "object",
            "properties": {**_PATIENT_PROPERTIES, **_PATIENT_ID_PROPERTY},
            "required": [],
        },
    },
    {
        "name": "save_patient",
        "description": "Save the patient record. Call this ONLY after you have read all the "
        "information back and the caller has explicitly confirmed it is correct. "
        "For a new patient send every collected field. For an update send patient_id "
        "and the fields that changed.",
        "parameters": {
            "type": "object",
            "properties": {**_PATIENT_PROPERTIES, **_PATIENT_ID_PROPERTY},
            "required": [],
        },
    },
]

# --- Helpers -------------------------------------------------------------------------


def _spoken_field(name: str) -> str:
    return name.replace("_", " ")


def _collected_fields(arguments: dict[str, Any]) -> dict[str, Any]:
    """Keep only patient fields that actually carry a value.

    LLMs often send "" or null for things the caller skipped, and occasionally
    invent extra keys; neither should fail a registration.
    """
    return {
        key: value
        for key, value in arguments.items()
        if key in PATIENT_FIELDS and value is not None and str(value).strip() != ""
    }


def _describe_errors(errors: dict[str, str]) -> str:
    return " ".join(
        f"{_spoken_field(field)}: "
        + ("still needed." if message == "This field is required." else message)
        for field, message in errors.items()
    )


def _parse(fields: dict[str, Any], *, updating: bool) -> tuple[Any, dict[str, str]]:
    model = PatientUpdate if updating else PatientCreate
    try:
        return model(**fields), {}
    except ValidationError as exc:
        return None, field_errors(exc)


def _existing_patient_id(session: Session, arguments: dict[str, Any], call_id: str | None) -> str | None:
    """Which record a save should update, if any.

    Either the agent passed a patient_id (returning caller), or this same call
    already saved a patient - in which case a second save is a correction or a
    retried request, and must not create a duplicate.
    """
    patient_id = str(arguments.get("patient_id") or "").strip()
    if patient_id:
        return patient_id
    if call_id:
        call = call_service.get_call(session, call_id)
        if call and call.patient_id:
            return call.patient_id
    return None


# --- Handlers ------------------------------------------------------------------------


def lookup_patient(session: Session, arguments: dict[str, Any], **_context: Any) -> str:
    digits = normalise_phone(arguments.get("phone_number"))
    if not isinstance(digits, str) or len(digits) != 10:
        count = len(digits) if isinstance(digits, str) else 0
        return (
            f"INVALID PHONE NUMBER: received {count} digits, a U.S. number has 10. "
            "Ask the caller to repeat their full phone number including area code."
        )
    patient = patient_service.find_by_phone(session, digits)
    if patient is None:
        return "NO EXISTING RECORD for this phone number. Continue registering a new patient."
    return (
        f"EXISTING RECORD FOUND for {patient.first_name} {patient.last_name}, "
        f"patient_id {patient.patient_id}. Tell the caller it looks like we already have a "
        f"record for {patient.first_name} {patient.last_name} and ask whether they would like "
        "to update their information instead. If yes, collect only what changed and pass this "
        "patient_id to save_patient. If they are a different person, continue with a new registration."
    )


def validate_patient(session: Session, arguments: dict[str, Any], **_context: Any) -> str:
    updating = bool(str(arguments.get("patient_id") or "").strip())
    _, errors = _parse(_collected_fields(arguments), updating=updating)
    if errors:
        return f"NOT VALID YET. Ask the caller only about these fields. {_describe_errors(errors)}"
    return "ALL VALID. Read the information back to the caller and ask them to confirm it."


def save_patient(
    session: Session,
    arguments: dict[str, Any],
    *,
    call_id: str | None = None,
    caller_number: str | None = None,
) -> str:
    fields = _collected_fields(arguments)
    patient_id = _existing_patient_id(session, arguments, call_id)
    data, errors = _parse(fields, updating=patient_id is not None)
    if errors:
        return f"NOT SAVED. Ask the caller to correct these fields, then try again. {_describe_errors(errors)}"

    try:
        if patient_id is not None:
            patient = patient_service.update_patient(session, patient_id, data)
            outcome = "updated"
        else:
            patient = patient_service.create_patient(session, data)
            outcome = "registered"
    except patient_service.PatientNotFound:
        return (
            "NOT SAVED. That patient_id does not exist. Register the caller as a new patient: "
            "call save_patient again with all fields and no patient_id."
        )

    if call_id:
        call_service.record_save(session, call_id, patient.patient_id, outcome, caller_number)

    # Observability: the final payload that was written, one JSON line.
    logger.info(
        json.dumps(
            {
                "event": "patient_saved",
                "outcome": outcome,
                "call_id": call_id,
                "patient_id": patient.patient_id,
                "payload": data.model_dump(mode="json", exclude_unset=True),
            }
        )
    )
    verb = "updated" if outcome == "updated" else "registered"
    return (
        f"SAVED. {patient.first_name} {patient.last_name} is {verb}. "
        f"Tell the caller they are all set, using their first name, {patient.first_name}."
    )


HANDLERS = {
    "lookup_patient": lookup_patient,
    "validate_patient": validate_patient,
    "save_patient": save_patient,
}


def run_tool(
    session: Session,
    name: str,
    arguments: dict[str, Any],
    *,
    call_id: str | None = None,
    caller_number: str | None = None,
) -> str:
    """Run one tool call and always return a sentence, whatever goes wrong."""
    handler = HANDLERS.get(name)
    if handler is None:
        result = f"Unknown tool {name}. Continue the conversation without it."
    else:
        try:
            result = handler(session, arguments, call_id=call_id, caller_number=caller_number)
        except Exception:
            session.rollback()
            logger.exception("Tool %s failed (call %s)", name, call_id)
            result = SYSTEM_ERROR if name == "save_patient" else (
                "A system error occurred and this check could not be completed. "
                "Apologise briefly and continue."
            )
    logger.info(
        json.dumps(
            {"event": "tool_call", "call_id": call_id, "tool": name, "arguments": arguments, "result": result},
            default=str,
        )
    )
    return " ".join(result.split())  # the platform requires a single-line string

