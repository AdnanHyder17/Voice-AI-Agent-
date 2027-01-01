"""Database tables.

Constraints are declared here as well as in the Pydantic schemas on purpose:
the schemas produce readable error messages, and these CHECK / NOT NULL
constraints make the database reject bad rows even if a code path skips them.
"""

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.constants import CALL_OUTCOMES, SEX_VALUES, STATE_CODES
from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid.uuid4())


def _in_list(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def _ten_digit_checks(column: str, name: str, *, nullable: bool) -> list[CheckConstraint]:
    """'Exactly ten digits', written once per database because the syntax differs:
    SQLite has GLOB, PostgreSQL has regular expressions."""
    null_ok = f"{column} IS NULL OR " if nullable else ""
    return [
        CheckConstraint(
            f"{null_ok}(length({column}) = 10 AND {column} NOT GLOB '*[^0-9]*')", name=name
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(f"{null_ok}{column} ~ '^[0-9]{{10}}$'", name=name).ddl_if(
            dialect="postgresql"
        ),
    ]


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint("length(first_name) BETWEEN 1 AND 50", name="ck_first_name_length"),
        CheckConstraint("length(last_name) BETWEEN 1 AND 50", name="ck_last_name_length"),
        CheckConstraint(_in_list("sex", SEX_VALUES), name="ck_sex_enum"),
        *_ten_digit_checks("phone_number", "ck_phone_10_digits", nullable=False),
        *_ten_digit_checks(
            "emergency_contact_phone", "ck_emergency_phone_10_digits", nullable=True
        ),
        CheckConstraint("length(city) BETWEEN 1 AND 100", name="ck_city_length"),
        CheckConstraint(_in_list("state", STATE_CODES), name="ck_state_code"),
        CheckConstraint("length(zip_code) IN (5, 10)", name="ck_zip_length"),
        CheckConstraint("length(address_line_1) >= 1", name="ck_address_present"),
    )

    patient_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)

    first_name: Mapped[str] = mapped_column(String(50))
    last_name: Mapped[str] = mapped_column(String(50), index=True)
    date_of_birth: Mapped[date] = mapped_column(Date)
    sex: Mapped[str] = mapped_column(String(20))
    phone_number: Mapped[str] = mapped_column(String(10), index=True)
    email: Mapped[str | None] = mapped_column(String(254))

    address_line_1: Mapped[str] = mapped_column(String(200))
    address_line_2: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(2))
    zip_code: Mapped[str] = mapped_column(String(10))

    insurance_provider: Mapped[str | None] = mapped_column(String(100))
    insurance_member_id: Mapped[str | None] = mapped_column(String(50))
    preferred_language: Mapped[str] = mapped_column(String(50), default="English")
    emergency_contact_name: Mapped[str | None] = mapped_column(String(100))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(10))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    # Soft delete: rows are never removed, only stamped. Every read filters on this.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CallLog(Base):
    """One row per phone call, written from the voice platform's webhooks."""

    __tablename__ = "call_logs"
    __table_args__ = (
        CheckConstraint(
            "outcome IS NULL OR " + _in_list("outcome", CALL_OUTCOMES), name="ck_call_outcome"
        ),
    )

    call_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str | None] = mapped_column(
        ForeignKey("patients.patient_id"), index=True
    )
    caller_number: Mapped[str | None] = mapped_column(String(20))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_reason: Mapped[str | None] = mapped_column(String(100))
    outcome: Mapped[str | None] = mapped_column(String(20))
    summary: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
