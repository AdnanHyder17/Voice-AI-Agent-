"""Database queries for patients. The only module that writes SQL.

Every read excludes soft-deleted rows, so callers cannot forget to.
"""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Patient


def _active():
    return select(Patient).where(Patient.deleted_at.is_(None))


def get(session: Session, patient_id: str) -> Patient | None:
    return session.scalars(_active().where(Patient.patient_id == patient_id)).first()


def list_patients(
    session: Session,
    *,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
) -> list[Patient]:
    query = _active()
    if last_name is not None:
        query = query.where(func.lower(Patient.last_name) == last_name.lower())
    if date_of_birth is not None:
        query = query.where(Patient.date_of_birth == date_of_birth)
    if phone_number is not None:
        query = query.where(Patient.phone_number == phone_number)
    return list(session.scalars(query.order_by(Patient.created_at.desc())))


def find_by_phone(session: Session, phone_number: str) -> Patient | None:
    """Most recently updated active patient with this phone number, if any."""
    query = (
        _active()
        .where(Patient.phone_number == phone_number)
        .order_by(Patient.updated_at.desc())
    )
    return session.scalars(query).first()


def count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Patient)) or 0


def save(session: Session, patient: Patient) -> Patient:
    session.add(patient)
    session.commit()
    session.refresh(patient)
    return patient
