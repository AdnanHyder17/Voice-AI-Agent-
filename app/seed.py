"""Demo records, inserted once into an empty database. All data is fictional."""

import logging

from sqlalchemy.orm import Session

from app import repository
from app.schemas import PatientCreate
from app.services import patients as patient_service

logger = logging.getLogger(__name__)

SEED_PATIENTS = [
    {
        "first_name": "Jane",
        "last_name": "Sample",
        "date_of_birth": "04/12/1985",
        "sex": "Female",
        "phone_number": "5550100001",
        "email": "jane.sample@example.com",
        "address_line_1": "100 Demo Street",
        "address_line_2": "Apt 2B",
        "city": "Springfield",
        "state": "IL",
        "zip_code": "62701",
        "insurance_provider": "Example Health Plan",
        "insurance_member_id": "EXH123456",
        "emergency_contact_name": "John Sample",
        "emergency_contact_phone": "5550100002",
    },
    {
        "first_name": "Carlos",
        "last_name": "Ejemplo",
        "date_of_birth": "11/03/1972",
        "sex": "Male",
        "phone_number": "5550100003",
        "address_line_1": "250 Placeholder Avenue",
        "city": "Austin",
        "state": "TX",
        "zip_code": "78701-1234",
        "preferred_language": "Spanish",
    },
]


def seed_if_empty(session: Session) -> int:
    """Insert the demo patients if the table has never held a row."""
    if repository.count(session) > 0:
        return 0
    for record in SEED_PATIENTS:
        patient_service.create_patient(session, PatientCreate(**record))
    logger.info("Seeded %d demo patients", len(SEED_PATIENTS))
    return len(SEED_PATIENTS)
