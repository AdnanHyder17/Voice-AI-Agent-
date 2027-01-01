"""Patient schemas and field validators.

This module is the single source of truth for what a valid patient looks like.
Both entry points use it: the REST routes and the voice agent's tools. Each
field type below first normalises the input (so "(415) 555-0134" and
"4155550134" are the same thing) and then validates it, raising a message
written to be read aloud to a caller as well as returned in JSON.
"""

import re
from datetime import date, datetime, timezone
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    PlainSerializer,
    ValidationError,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.constants import SEX_ALIASES, SEX_VALUES, STATE_CODES, US_STATES

EARLIEST_BIRTH_YEAR = 1900
REQUIRED_FIELDS = (
    "first_name",
    "last_name",
    "date_of_birth",
    "sex",
    "phone_number",
    "address_line_1",
    "city",
    "state",
    "zip_code",
)


def _error(message: str) -> PydanticCustomError:
    """A validation error whose message is shown as-is (no 'Value error,' prefix)."""
    return PydanticCustomError("invalid_value", message)  # type: ignore[arg-type]


# --- Normalisers (run before type validation) --------------------------------


def _clean_text(value: Any) -> Any:
    """Trim and collapse whitespace; leave non-strings for Pydantic to reject."""
    if isinstance(value, str):
        return " ".join(value.split())
    return value


def _blank_to_none(value: Any) -> Any:
    """Optional fields: treat '' or whitespace as 'not provided'."""
    value = _clean_text(value)
    return None if value == "" else value


# --- Field rules ---------------------------------------------------------------


def _check_name(value: str) -> str:
    value = value.replace("\u2019", "'")  # curly apostrophe from keyboards / STT
    if not 1 <= len(value) <= 50:
        raise _error("Name must be between 1 and 50 characters.")
    if not all(ch.isalpha() or ch in "-' " for ch in value) or not value[0].isalpha():
        raise _error("Name may contain only letters, hyphens and apostrophes.")
    return value


def parse_date(value: Any) -> Any:
    """Accept MM/DD/YYYY (the documented format), MM-DD-YYYY or ISO YYYY-MM-DD."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise _error("Date of birth must be a date in MM/DD/YYYY format.")
    text = value.strip()
    for fmt in ("%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise _error("Date of birth must be a real calendar date in MM/DD/YYYY format.")


def _check_birth_date(value: date) -> date:
    if value > date.today():
        raise _error("Date of birth cannot be in the future.")
    if value.year < EARLIEST_BIRTH_YEAR:
        raise _error(f"Date of birth cannot be before {EARLIEST_BIRTH_YEAR}.")
    return value


def _normalise_sex(value: Any) -> Any:
    if isinstance(value, str):
        return SEX_ALIASES.get(" ".join(value.lower().split()), value)
    return value


def _check_sex(value: str) -> str:
    if value not in SEX_VALUES:
        raise _error("Sex must be one of: Male, Female, Other, or Decline to Answer.")
    return value


def normalise_phone(value: Any) -> Any:
    """Strip punctuation and a leading US country code, leaving bare digits."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return value
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits


def _check_phone(value: str) -> str:
    # Deliberately lenient: exactly 10 digits. Stricter NANP rules would reject
    # the made-up numbers people use when testing (e.g. 123-456-7890).
    if not value.isdigit() or len(value) != 10:
        count = len(value) if value.isdigit() else 0
        raise _error(
            f"Phone number must be a 10-digit U.S. number; received {count} digits."
        )
    return value


def _normalise_state(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    text = " ".join(value.split())
    return US_STATES.get(text.lower(), text.upper())


def _check_state(value: str) -> str:
    if value not in STATE_CODES:
        raise _error("State must be a valid two-letter U.S. state abbreviation.")
    return value


def _normalise_zip(value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool):
        value = f"{value:05d}"
    if not isinstance(value, str):
        return value
    text = value.replace(" ", "")
    if re.fullmatch(r"\d{9}", text):  # ZIP+4 spoken without the dash
        return f"{text[:5]}-{text[5:]}"
    return text


def _check_zip(value: str) -> str:
    if not re.fullmatch(r"\d{5}(-\d{4})?", value):
        raise _error("ZIP code must be 5 digits, or ZIP+4 in the form 12345-6789.")
    return value


def _max_length(limit: int, label: str):
    def check(value: str) -> str:
        if not 1 <= len(value) <= limit:
            raise _error(f"{label} must be between 1 and {limit} characters.")
        return value

    return check


def _normalise_member_id(value: Any) -> Any:
    value = _blank_to_none(value)
    if isinstance(value, str):
        return re.sub(r"[\s\-]", "", value).upper()
    return value


def _check_member_id(value: str) -> str:
    if not value.isalnum() or len(value) > 50:
        raise _error("Insurance member ID must be letters and numbers only, up to 50 characters.")
    return value


def _normalise_language(value: Any) -> Any:
    value = _blank_to_none(value)
    return value.title() if isinstance(value, str) else value


# --- Reusable field types --------------------------------------------------------

Name = Annotated[str, BeforeValidator(_clean_text), AfterValidator(_check_name)]
BirthDate = Annotated[date, BeforeValidator(parse_date), AfterValidator(_check_birth_date)]
Sex = Annotated[str, BeforeValidator(_normalise_sex), AfterValidator(_check_sex)]
Phone = Annotated[str, BeforeValidator(normalise_phone), AfterValidator(_check_phone)]
State = Annotated[str, BeforeValidator(_normalise_state), AfterValidator(_check_state)]
ZipCode = Annotated[str, BeforeValidator(_normalise_zip), AfterValidator(_check_zip)]
Street = Annotated[
    str, BeforeValidator(_clean_text), AfterValidator(_max_length(200, "Street address"))
]
City = Annotated[str, BeforeValidator(_clean_text), AfterValidator(_max_length(100, "City"))]
Email = Annotated[
    EmailStr, BeforeValidator(_blank_to_none), AfterValidator(lambda v: v.lower())
]
MemberId = Annotated[
    str, BeforeValidator(_normalise_member_id), AfterValidator(_check_member_id)
]
Language = Annotated[
    str, BeforeValidator(_normalise_language), AfterValidator(_max_length(50, "Language"))
]


def _optional_text(limit: int, label: str):
    return Annotated[
        str, BeforeValidator(_blank_to_none), AfterValidator(_max_length(limit, label))
    ]


AddressLine2 = _optional_text(100, "Address line 2")
InsuranceProvider = _optional_text(100, "Insurance provider")
ContactName = _optional_text(100, "Emergency contact name")


def _optional(inner: Any) -> Any:
    """`inner | None`, where an empty string counts as 'not provided'."""
    return Annotated[inner | None, BeforeValidator(_blank_to_none)]


OptEmail = _optional(Email)
OptAddressLine2 = _optional(AddressLine2)
OptInsuranceProvider = _optional(InsuranceProvider)
OptMemberId = _optional(MemberId)
OptLanguage = _optional(Language)
OptContactName = _optional(ContactName)
OptPhone = _optional(Phone)

# --- Request / response models ---------------------------------------------------


class PatientCreate(BaseModel):
    """Body of POST /patients and the payload the voice agent saves."""

    model_config = ConfigDict(extra="forbid")

    first_name: Name
    last_name: Name
    date_of_birth: BirthDate
    sex: Sex
    phone_number: Phone
    email: OptEmail = None
    address_line_1: Street
    address_line_2: OptAddressLine2 = None
    city: City
    state: State
    zip_code: ZipCode
    insurance_provider: OptInsuranceProvider = None
    insurance_member_id: OptMemberId = None
    preferred_language: OptLanguage = None  # None -> database default "English"
    emergency_contact_name: OptContactName = None
    emergency_contact_phone: OptPhone = None


class PatientUpdate(BaseModel):
    """Body of PUT /patients/{id}. Only the fields that are sent are changed."""

    model_config = ConfigDict(extra="forbid")

    first_name: Name | None = None
    last_name: Name | None = None
    date_of_birth: BirthDate | None = None
    sex: Sex | None = None
    phone_number: Phone | None = None
    email: OptEmail = None
    address_line_1: Street | None = None
    address_line_2: OptAddressLine2 = None
    city: City | None = None
    state: State | None = None
    zip_code: ZipCode | None = None
    insurance_provider: OptInsuranceProvider = None
    insurance_member_id: OptMemberId = None
    preferred_language: OptLanguage = None
    emergency_contact_name: OptContactName = None
    emergency_contact_phone: OptPhone = None

    @model_validator(mode="after")
    def _required_fields_cannot_be_cleared(self) -> "PatientUpdate":
        # Optional fields may be set to null to clear them; required ones may not.
        for field in REQUIRED_FIELDS + ("preferred_language",):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise PydanticCustomError(
                    "required_field", f"{field} is required and cannot be empty."  # type: ignore[arg-type]
                )
        return self


def _format_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:  # SQLite returns naive datetimes; they are stored as UTC
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


UsDate = Annotated[date, PlainSerializer(lambda d: d.strftime("%m/%d/%Y"), return_type=str)]
Timestamp = Annotated[datetime, PlainSerializer(_format_timestamp, return_type=str)]


class PatientOut(BaseModel):
    """A patient as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    patient_id: str
    first_name: str
    last_name: str
    date_of_birth: UsDate
    sex: str
    phone_number: str
    email: str | None
    address_line_1: str
    address_line_2: str | None
    city: str
    state: str
    zip_code: str
    insurance_provider: str | None
    insurance_member_id: str | None
    preferred_language: str
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    created_at: Timestamp
    updated_at: Timestamp
    deleted_at: Timestamp | None = None


class CallOut(BaseModel):
    """One phone call, as returned by GET /patients/{id}/calls."""

    model_config = ConfigDict(from_attributes=True)

    call_id: str
    patient_id: str | None
    caller_number: str | None
    outcome: str | None
    ended_reason: str | None
    started_at: Timestamp | None
    ended_at: Timestamp | None
    summary: str | None
    transcript: str | None
    created_at: Timestamp


# --- Error formatting --------------------------------------------------------------


def format_errors(raw_errors: list[Any]) -> dict[str, str]:
    """Flatten Pydantic error dicts into {field_name: human-readable message}.

    Works for errors raised by the models directly and for the ones FastAPI
    raises on a request, whose locations start with "body" / "query" / "path".
    """
    errors: dict[str, str] = {}
    for err in raw_errors:
        loc = [part for part in err.get("loc", ()) if part not in ("body", "query", "path")]
        field = str(loc[0]) if loc else "body"
        kind = err.get("type", "")
        if kind == "missing":
            message = "This field is required."
        elif kind == "extra_forbidden":
            message = "Unknown field."
        elif kind in ("invalid_value", "required_field"):
            message = err["msg"]
        elif field == "email":
            message = "Email must be a valid email address."
        else:
            message = err.get("msg", "Invalid value.")
        errors.setdefault(field, message)
    return errors


def field_errors(exc: ValidationError) -> dict[str, str]:
    return format_errors(exc.errors())
