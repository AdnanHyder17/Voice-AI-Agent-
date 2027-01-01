"""Patient operations shared by the REST API and the voice agent.

Callers pass already-validated schema objects, so every write in the system
goes through the same rules no matter where it started.
"""

from datetime import date

from sqlalchemy.orm import Session

from app import repository
from app.models import Patient, utcnow
from app.schemas import PatientCreate, PatientUpdate


class PatientNotFound(Exception):
    def __init__(self, patient_id: str):
        super().__init__(f"No patient found with id {patient_id}.")
        self.patient_id = patient_id


def create_patient(session: Session, data: PatientCreate) -> Patient:
    # exclude_none lets the column default ("English") apply when language is omitted
    patient = Patient(**data.model_dump(exclude_none=True))
    return repository.save(session, patient)


def get_patient(session: Session, patient_id: str) -> Patient:
    patient = repository.get(session, patient_id)
    if patient is None:
        raise PatientNotFound(patient_id)
    return patient


def list_patients(
    session: Session,
    *,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
) -> list[Patient]:
    return repository.list_patients(
        session, last_name=last_name, date_of_birth=date_of_birth, phone_number=phone_number
    )


def find_by_phone(session: Session, phone_number: str) -> Patient | None:
    return repository.find_by_phone(session, phone_number)


def update_patient(session: Session, patient_id: str, data: PatientUpdate) -> Patient:
    patient = get_patient(session, patient_id)
    # exclude_unset: only fields the client actually sent are touched
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(patient, field, value)
    patient.updated_at = utcnow()
    return repository.save(session, patient)


def soft_delete_patient(session: Session, patient_id: str) -> Patient:
    patient = get_patient(session, patient_id)
    now = utcnow()
    patient.deleted_at = now
    patient.updated_at = now
    return repository.save(session, patient)
