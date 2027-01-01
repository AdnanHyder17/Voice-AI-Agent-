"""Vercel entry point.

Vercel's FastAPI support looks for an ASGI app named `app` in a root-level
entry file and serves it as a serverless function. The application itself
lives in the app/ package; local development runs `uvicorn app.main:app`.
"""

from app.main import app, startup

# Serverless platforms do not reliably run ASGI lifespan events, so create the
# tables (and seed data) when the function instance is first loaded.
startup()

__all__ = ["app"]
