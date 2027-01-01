"""Webhook called by the voice platform (Vapi) during and after a phone call.

This is the telephony boundary: it understands Vapi's message format and
nothing else. Business rules live in app.voice.tools and the service layer.

Two message types matter:

* "tool-calls"          The LLM wants to run one or more tools. Vapi requires an
                        HTTP 200 with {"results": [{"toolCallId", "result"}]};
                        any other status is discarded and the agent hears
                        nothing. So failures are reported inside `result`.
* "end-of-call-report"  Sent once after hang-up, with the transcript. It is the
                        only record of calls that dropped before saving.
"""

import hmac
import json
import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.responses import ApiError, success
from app.config import get_settings
from app.db import get_session
from app.services import calls as call_service
from app.voice.tools import run_tool

logger = logging.getLogger("app.voice")
router = APIRouter(prefix="/vapi", tags=["voice"])


def verify_secret(
    x_vapi_secret: Annotated[str | None, Header()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Only the voice platform may call this endpoint.

    Accepts the shared secret in X-Vapi-Secret or as a Bearer token, the two
    forms Vapi can send. Fails closed: with no secret configured, every
    request is refused.
    """
    expected = get_settings().vapi_webhook_secret
    supplied = x_vapi_secret or (authorization or "").removeprefix("Bearer ").strip()
    if not expected or not supplied or not hmac.compare_digest(supplied, expected):
        raise ApiError(401, "unauthorized", "Missing or invalid webhook secret.")


def _arguments(raw: Any) -> dict[str, Any]:
    """Tool arguments arrive as an object, or as a JSON string from some models."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _timestamp(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _call_context(message: dict[str, Any]) -> tuple[str | None, str | None]:
    call = message.get("call") or {}
    customer = message.get("customer") or call.get("customer") or {}
    return call.get("id"), customer.get("number")


def _handle_tool_calls(session: Session, message: dict[str, Any]) -> JSONResponse:
    call_id, caller_number = _call_context(message)
    results = []
    for tool_call in message.get("toolCallList") or []:
        function = tool_call.get("function") or {}
        result = run_tool(
            session,
            function.get("name", ""),
            _arguments(function.get("arguments")),
            call_id=call_id,
            caller_number=caller_number,
        )
        results.append({"toolCallId": tool_call.get("id"), "result": result})
    return JSONResponse({"results": results})


def _handle_end_of_call(session: Session, message: dict[str, Any]) -> None:
    call_id, caller_number = _call_context(message)
    if not call_id:
        return
    artifact = message.get("artifact") or {}
    analysis = message.get("analysis") or {}
    call = call_service.record_end(
        session,
        call_id,
        caller_number=caller_number,
        started_at=_timestamp(message.get("startedAt")),
        ended_at=_timestamp(message.get("endedAt")),
        ended_reason=message.get("endedReason"),
        summary=analysis.get("summary") or message.get("summary"),
        transcript=artifact.get("transcript") or message.get("transcript"),
    )
    logger.info(
        json.dumps(
            {
                "event": "call_ended",
                "call_id": call_id,
                "outcome": call.outcome,
                "ended_reason": call.ended_reason,
                "patient_id": call.patient_id,
                "transcript": call.transcript,
            }
        )
    )


@router.post("/webhook", dependencies=[Depends(verify_secret)], summary="Vapi server messages")
def vapi_webhook(
    payload: Annotated[dict[str, Any], Body()],
    session: Annotated[Session, Depends(get_session)],
) -> JSONResponse:
    message = payload.get("message") or {}
    message_type = message.get("type")

    if message_type == "tool-calls":
        return _handle_tool_calls(session, message)

    if message_type == "end-of-call-report":
        try:
            _handle_end_of_call(session, message)
        except Exception:  # a logging failure must not make Vapi think delivery failed
            session.rollback()
            logger.exception("Could not store end-of-call report")

    return success({"received": message_type})
