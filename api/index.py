"""Vercel entry point.

Vercel serves the ASGI app exported from this file as a serverless function;
vercel.json routes every path to it. The application itself lives in app/.
"""

from app.main import app, startup

# Serverless platforms do not reliably run ASGI lifespan events, so create the
# tables (and seed data) when the function instance is first loaded.
startup()

__all__ = ["app"]
