"""Application entry point: wiring, startup and error handling."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import patients as patients_api
from app.api.responses import ApiError, failure, success
from app.config import get_settings
from app.db import SessionLocal, init_db
from app.schemas import format_errors
from app.seed import seed_if_empty
from app.services.patients import PatientNotFound
from app.voice import webhook as voice_webhook

logger = logging.getLogger("app")


_started = False


def startup() -> None:
    """Configure logging, create tables and seed demo data. Runs once per process.

    Called from the ASGI lifespan below, and directly by the serverless entry
    point (api/index.py), where lifespan events are not guaranteed to fire.
    """
    global _started
    if _started:
        return
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    init_db()
    if settings.seed_data:
        with SessionLocal() as session:
            seed_if_empty(session)
    _started = True
    logger.info("Service started")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    startup()
    yield


app = FastAPI(
    title="Patient Registration API",
    description="REST API behind the voice registration agent. "
    'Every response is wrapped as {"data": ..., "error": ...}.',
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(patients_api.router)
app.include_router(voice_webhook.router)


@app.get("/health", tags=["system"], summary="Liveness and database check")
def health() -> JSONResponse:
    with SessionLocal() as session:
        session.execute(text("SELECT 1"))
    return success({"status": "ok"})


# --- Error handling: every failure leaves in the same envelope ---------------------


@app.exception_handler(ApiError)
async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
    return failure(exc.status_code, exc.code, exc.message, exc.fields)


@app.exception_handler(PatientNotFound)
async def handle_not_found(_request: Request, exc: PatientNotFound) -> JSONResponse:
    return failure(404, "not_found", str(exc))


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    # A body that is not parseable JSON (or not a JSON object) is a malformed
    # request (400). A well-formed body with invalid values is 422.
    malformed = any(
        err["type"] in ("json_invalid", "model_attributes_type", "dict_type")
        or (err["type"] == "missing" and tuple(err["loc"]) == ("body",))
        for err in errors
    )
    if malformed:
        return failure(400, "malformed_request", "Request body must be a JSON object.")
    if any(err["loc"] and err["loc"][0] in ("query", "path") for err in errors):
        return failure(400, "invalid_query", "Invalid query parameter.", format_errors(errors))
    return failure(
        422, "validation_error", "One or more fields are invalid.", format_errors(errors)
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code == 404:
        message = f"No route matches {request.method} {request.url.path}."
        logger.info("%s root_path=%r", message, request.scope.get("root_path"))
        return failure(404, "not_found", message)
    codes = {405: "method_not_allowed"}
    return failure(exc.status_code, codes.get(exc.status_code, "http_error"), str(exc.detail))


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return failure(500, "internal_error", "An unexpected error occurred.")
