"""REST endpoints for patient records.

Routes stay thin: parse the request, call the service layer, wrap the result.
Body validation is done by the Pydantic models in app.schemas; the resulting
errors are turned into enveloped 422 responses by the handlers in app.main.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.responses import ApiError, success
from app.db import get_session
from app.models import Patient
from app.schemas import (
    CallOut,
    PatientCreate,
    PatientOut,
    PatientUpdate,
    normalise_phone,
    parse_date,
)
from app.services import calls as call_service
from app.services import patients as patient_service

router = APIRouter(prefix="/patients", tags=["patients"])

DbSession = Annotated[Session, Depends(get_session)]


def serialise(patient: Patient) -> dict:
    return PatientOut.model_validate(patient).model_dump()


def valid_patient_id(patient_id: str) -> str:
    """Reject ids that are not UUIDs with a 400, before touching the database."""
    try:
        return str(uuid.UUID(patient_id))
    except ValueError:
        raise ApiError(400, "invalid_id", "patient_id must be a valid UUID.") from None


PatientId = Annotated[str, Depends(valid_patient_id)]


def _date_filter(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return parse_date(value)
    except ValueError:
        raise ApiError(
            400,
            "invalid_query",
            "Invalid query parameter.",
            {"date_of_birth": "Use MM/DD/YYYY or YYYY-MM-DD."},
        ) from None


def _phone_filter(value: str | None) -> str | None:
    if value is None:
        return None
    digits = normalise_phone(value)
    if len(digits) != 10:
        raise ApiError(
            400,
            "invalid_query",
            "Invalid query parameter.",
            {"phone_number": "Use a 10-digit U.S. phone number."},
        )
    return digits


@router.get("", summary="List patients")
def list_patients(
    session: DbSession,
    last_name: Annotated[str | None, Query(max_length=50, description="Exact match, case-insensitive")] = None,
    date_of_birth: Annotated[str | None, Query(description="MM/DD/YYYY or YYYY-MM-DD")] = None,
    phone_number: Annotated[str | None, Query(description="10 digits; punctuation is ignored")] = None,
) -> JSONResponse:
    patients = patient_service.list_patients(
        session,
        last_name=last_name.strip() if last_name else None,
        date_of_birth=_date_filter(date_of_birth),
        phone_number=_phone_filter(phone_number),
    )
    return success([serialise(patient) for patient in patients])


@router.get("/{patient_id}", summary="Get one patient")
def get_patient(patient_id: PatientId, session: DbSession) -> JSONResponse:
    return success(serialise(patient_service.get_patient(session, patient_id)))


@router.post("", status_code=201, summary="Create a patient")
def create_patient(body: PatientCreate, session: DbSession) -> JSONResponse:
    patient = patient_service.create_patient(session, body)
    return success(serialise(patient), status_code=201)


@router.put("/{patient_id}", summary="Update a patient (partial updates allowed)")
def update_patient(patient_id: PatientId, body: PatientUpdate, session: DbSession) -> JSONResponse:
    patient = patient_service.update_patient(session, patient_id, body)
    return success(serialise(patient))


@router.delete("/{patient_id}", summary="Soft-delete a patient")
def delete_patient(patient_id: PatientId, session: DbSession) -> JSONResponse:
    patient = patient_service.soft_delete_patient(session, patient_id)
    return success(serialise(patient))


@router.get("/{patient_id}/calls", summary="List a patient's calls, with transcripts")
def list_patient_calls(patient_id: PatientId, session: DbSession) -> JSONResponse:
    patient = patient_service.get_patient(session, patient_id)
    calls = call_service.list_for_patient(session, patient.patient_id)
    return success([CallOut.model_validate(call).model_dump() for call in calls])
