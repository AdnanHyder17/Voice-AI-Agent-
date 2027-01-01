"""Patient operations against a real (in-memory) database."""

import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Patient
from app.schemas import PatientCreate, PatientOut, PatientUpdate
from app.seed import seed_if_empty
from app.services import patients as service


def create(session, payload: dict, **overrides) -> Patient:
    return service.create_patient(session, PatientCreate(**{**payload, **overrides}))


def test_create_assigns_id_timestamps_and_defaults(session, valid_patient):
    patient = create(session, valid_patient)
    assert uuid.UUID(patient.patient_id)
    assert patient.created_at is not None and patient.updated_at is not None
    assert patient.deleted_at is None
    assert patient.preferred_language == "English"


def test_output_schema_formats_dates(session, valid_patient):
    out = PatientOut.model_validate(create(session, valid_patient)).model_dump()
    assert out["date_of_birth"] == "07/04/1990"
    assert out["created_at"].endswith("Z")
    assert out["deleted_at"] is None


def test_get_unknown_patient_raises(session):
    with pytest.raises(service.PatientNotFound):
        service.get_patient(session, str(uuid.uuid4()))


def test_list_filters(session, valid_patient):
    create(session, valid_patient)
    create(session, valid_patient, last_name="Davis", phone_number="2125550101", date_of_birth="01/02/1980")

    assert len(service.list_patients(session)) == 2
    assert [p.last_name for p in service.list_patients(session, last_name="davis")] == ["Davis"]
    assert len(service.list_patients(session, phone_number="4155550134")) == 1
    assert len(service.list_patients(session, date_of_birth=date(1980, 1, 2))) == 1
    assert service.list_patients(session, last_name="Nobody") == []


def test_partial_update_changes_only_sent_fields(session, valid_patient):
    patient = create(session, valid_patient, email="maria@example.com")
    created_at, first_updated = patient.created_at, patient.updated_at

    updated = service.update_patient(session, patient.patient_id, PatientUpdate(last_name="Davis"))

    assert updated.last_name == "Davis"
    assert updated.first_name == "Maria"
    assert updated.email == "maria@example.com"
    assert updated.created_at == created_at
    assert updated.updated_at >= first_updated


def test_update_can_clear_optional_field(session, valid_patient):
    patient = create(session, valid_patient, email="maria@example.com")
    updated = service.update_patient(session, patient.patient_id, PatientUpdate(email=None))
    assert updated.email is None


def test_soft_delete_hides_but_keeps_the_row(session, valid_patient):
    patient = create(session, valid_patient)
    deleted = service.soft_delete_patient(session, patient.patient_id)

    assert deleted.deleted_at is not None
    assert service.list_patients(session) == []
    assert service.find_by_phone(session, "4155550134") is None
    with pytest.raises(service.PatientNotFound):
        service.get_patient(session, patient.patient_id)
    # The row is still physically present.
    assert session.scalar(text("SELECT COUNT(*) FROM patients")) == 1


def test_find_by_phone(session, valid_patient):
    assert service.find_by_phone(session, "4155550134") is None
    patient = create(session, valid_patient)
    assert service.find_by_phone(session, "4155550134").patient_id == patient.patient_id


def test_database_rejects_bad_rows_even_without_the_schema(session):
    """The CHECK constraints are a second line of defence behind Pydantic."""
    session.add(
        Patient(
            first_name="Bad", last_name="Row", date_of_birth=date(1990, 1, 1),
            sex="Robot", phone_number="123", address_line_1="1 St",
            city="X", state="ZZ", zip_code="1",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_seed_runs_once(session):
    assert seed_if_empty(session) == 2
    assert seed_if_empty(session) == 0
    assert len(service.list_patients(session)) == 2
