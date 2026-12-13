"""Vercel Python runtime entrypoint.

Exposes the FastAPI app (app/main.py) as a serverless ASGI handler.
All routes (API + UI) are served by FastAPI; static/index.html is read
from the deployment bundle, and samples/ briefs are bundled for /api/samples.
"""

from app.main import app

__all__ = ["app"]
