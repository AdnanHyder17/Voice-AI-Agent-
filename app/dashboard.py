"""A read-only web page listing registered patients and their call transcripts.

The page is a single static HTML file. It loads its data in the browser from
the same REST API everyone else uses, so it needs no server-side templating.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

router = APIRouter(include_in_schema=False)

_PAGE = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")


@router.get("/", response_class=RedirectResponse)
def root() -> RedirectResponse:
    return RedirectResponse("/dashboard")


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    return HTMLResponse(_PAGE)
