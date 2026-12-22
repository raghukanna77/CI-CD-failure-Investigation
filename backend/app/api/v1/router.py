"""Version 1 API surface.

Routers are added here as modules land (auth, repositories, workflows,
investigations, analytics, webhooks). Keeping aggregation in one file makes the
public surface obvious at a glance.
"""

from __future__ import annotations

from fastapi import APIRouter

api_router = APIRouter()
