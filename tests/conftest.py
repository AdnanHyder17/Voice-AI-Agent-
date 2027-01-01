"""Test setup: an in-memory database, rebuilt for every test."""

import os

# Must be set before any app module is imported, because the engine is built at import.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SEED_DATA"] = "false"
os.environ["VAPI_WEBHOOK_SECRET"] = "test-secret"

import pytest  # noqa: E402

from app.db import Base, SessionLocal, engine, init_db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_database():
    init_db()
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def session():
    with SessionLocal() as db_session:
        yield db_session


@pytest.fixture
def valid_patient() -> dict:
    return {
        "first_name": "Maria",
        "last_name": "O'Neil-Garcia",
        "date_of_birth": "07/04/1990",
        "sex": "Female",
        "phone_number": "(415) 555-0134",
        "address_line_1": "12 Test Lane",
        "city": "San Francisco",
        "state": "California",
        "zip_code": "94107",
    }
