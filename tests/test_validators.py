"""Field validation rules: what is accepted, how it is normalised, what is rejected."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.schemas import PatientCreate, PatientUpdate, field_errors


def errors_for(payload: dict, model=PatientCreate) -> dict[str, str]:
    with pytest.raises(ValidationError) as caught:
        model(**payload)
    return field_errors(caught.value)


def test_valid_patient_is_normalised(valid_patient):
    patient = PatientCreate(**valid_patient)
    assert patient.phone_number == "4155550134"
    assert patient.state == "CA"
    assert patient.date_of_birth == date(1990, 7, 4)
    assert patient.last_name == "O'Neil-Garcia"
    assert patient.email is None


def test_missing_required_fields_are_each_reported():
    errors = errors_for({"first_name": "Maria"})
    assert set(errors) == {
        "last_name", "date_of_birth", "sex", "phone_number",
        "address_line_1", "city", "state", "zip_code",
    }
    assert errors["last_name"] == "This field is required."


@pytest.mark.parametrize("name", ["", "J4ne", "Jane!", "A" * 51, "-Jane"])
def test_invalid_names_rejected(valid_patient, name):
    assert "first_name" in errors_for({**valid_patient, "first_name": name})


@pytest.mark.parametrize("name", ["Anne-Marie", "D'Angelo", "José", "Mary Ann", "  Li  "])
def test_valid_names_accepted(valid_patient, name):
    assert PatientCreate(**{**valid_patient, "first_name": name}).first_name == name.strip()


@pytest.mark.parametrize(
    "value, expected",
    [("1990-07-04", date(1990, 7, 4)), ("7/4/1990", date(1990, 7, 4)), ("07-04-1990", date(1990, 7, 4))],
)
def test_date_formats_accepted(valid_patient, value, expected):
    assert PatientCreate(**{**valid_patient, "date_of_birth": value}).date_of_birth == expected


def test_future_date_of_birth_rejected(valid_patient):
    tomorrow = (date.today() + timedelta(days=1)).strftime("%m/%d/%Y")
    errors = errors_for({**valid_patient, "date_of_birth": tomorrow})
    assert errors["date_of_birth"] == "Date of birth cannot be in the future."


@pytest.mark.parametrize("value", ["02/30/1990", "13/01/1990", "next tuesday", "01/01/1095", 19900704])
def test_impossible_dates_rejected(valid_patient, value):
    assert "date_of_birth" in errors_for({**valid_patient, "date_of_birth": value})


@pytest.mark.parametrize(
    "value, expected",
    [("female", "Female"), ("M", "Male"), ("prefer not to say", "Decline to Answer"), ("Other", "Other")],
)
def test_sex_aliases(valid_patient, value, expected):
    assert PatientCreate(**{**valid_patient, "sex": value}).sex == expected


def test_unknown_sex_rejected(valid_patient):
    assert "sex" in errors_for({**valid_patient, "sex": "unknown"})


@pytest.mark.parametrize("value", ["415-555-0134", "+1 (415) 555-0134", "14155550134", "415.555.0134"])
def test_phone_formats_normalised(valid_patient, value):
    assert PatientCreate(**{**valid_patient, "phone_number": value}).phone_number == "4155550134"


@pytest.mark.parametrize("value", ["555", "41555501345", "", "phone"])
def test_bad_phone_rejected(valid_patient, value):
    assert "phone_number" in errors_for({**valid_patient, "phone_number": value})


def test_short_phone_message_says_how_many_digits(valid_patient):
    errors = errors_for({**valid_patient, "phone_number": "555"})
    assert "received 3 digits" in errors["phone_number"]


@pytest.mark.parametrize("value, expected", [("tx", "TX"), ("New York", "NY"), (" puerto rico ", "PR")])
def test_state_normalised(valid_patient, value, expected):
    assert PatientCreate(**{**valid_patient, "state": value}).state == expected


@pytest.mark.parametrize("value", ["ZZ", "Calif", "Ontario"])
def test_bad_state_rejected(valid_patient, value):
    assert "state" in errors_for({**valid_patient, "state": value})


@pytest.mark.parametrize(
    "value, expected", [("94107", "94107"), ("94107-1234", "94107-1234"), ("941071234", "94107-1234")]
)
def test_zip_accepted(valid_patient, value, expected):
    assert PatientCreate(**{**valid_patient, "zip_code": value}).zip_code == expected


@pytest.mark.parametrize("value", ["9410", "941077", "ABCDE", "94107-12"])
def test_bad_zip_rejected(valid_patient, value):
    assert "zip_code" in errors_for({**valid_patient, "zip_code": value})


def test_optional_fields_validated_and_normalised(valid_patient):
    patient = PatientCreate(
        **{
            **valid_patient,
            "email": "Maria@Example.COM",
            "insurance_member_id": "abc-123 456",
            "emergency_contact_phone": "415 555 0199",
            "preferred_language": "spanish",
        }
    )
    assert patient.email == "maria@example.com"
    assert patient.insurance_member_id == "ABC123456"
    assert patient.emergency_contact_phone == "4155550199"
    assert patient.preferred_language == "Spanish"


def test_blank_optional_fields_become_none(valid_patient):
    patient = PatientCreate(**{**valid_patient, "email": "", "address_line_2": "   "})
    assert patient.email is None
    assert patient.address_line_2 is None


def test_bad_optional_fields_rejected(valid_patient):
    errors = errors_for(
        {**valid_patient, "email": "not-an-email", "emergency_contact_phone": "123", "insurance_member_id": "A#1"}
    )
    assert errors["email"] == "Email must be a valid email address."
    assert set(errors) == {"email", "emergency_contact_phone", "insurance_member_id"}


def test_unknown_fields_rejected(valid_patient):
    assert errors_for({**valid_patient, "ssn": "000-00-0000"}) == {"ssn": "Unknown field."}


def test_update_allows_partial_payload():
    update = PatientUpdate(last_name="Davis")
    assert update.model_dump(exclude_unset=True) == {"last_name": "Davis"}


def test_update_validates_the_fields_it_receives():
    assert "phone_number" in errors_for({"phone_number": "555"}, PatientUpdate)


def test_update_cannot_clear_a_required_field():
    errors = errors_for({"last_name": None}, PatientUpdate)
    assert "last_name is required" in next(iter(errors.values()))


def test_update_can_clear_an_optional_field():
    update = PatientUpdate(email=None)
    assert update.model_dump(exclude_unset=True) == {"email": None}
