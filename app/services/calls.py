"""Call log operations: one row per phone call, linked to a patient when known."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CallLog


def get_call(session: Session, call_id: str) -> CallLog | None:
    return session.get(CallLog, call_id)


def _get_or_create(session: Session, call_id: str) -> CallLog:
    call = session.get(CallLog, call_id)
    if call is None:
        call = CallLog(call_id=call_id)
        session.add(call)
    return call


def record_save(
    session: Session, call_id: str, patient_id: str, outcome: str, caller_number: str | None
) -> CallLog:
    """Note that this call created or updated a patient."""
    call = _get_or_create(session, call_id)
    call.patient_id = patient_id
    # A call that registered a new patient stays "registered" even if the
    # caller corrects a detail afterwards.
    if call.outcome != "registered":
        call.outcome = outcome
    call.caller_number = caller_number or call.caller_number
    session.commit()
    return call


def record_end(
    session: Session,
    call_id: str,
    *,
    caller_number: str | None,
    started_at: datetime | None,
    ended_at: datetime | None,
    ended_reason: str | None,
    summary: str | None,
    transcript: str | None,
) -> CallLog:
    """Store the end-of-call report. A call that never saved anything is 'abandoned'."""
    call = _get_or_create(session, call_id)
    call.caller_number = caller_number or call.caller_number
    call.started_at = started_at
    call.ended_at = ended_at
    call.ended_reason = ended_reason
    call.summary = summary
    call.transcript = transcript
    if call.outcome is None:
        call.outcome = "abandoned"
    session.commit()
    return call


def list_for_patient(session: Session, patient_id: str) -> list[CallLog]:
    query = (
        select(CallLog)
        .where(CallLog.patient_id == patient_id)
        .order_by(CallLog.created_at.desc())
    )
    return list(session.scalars(query))
