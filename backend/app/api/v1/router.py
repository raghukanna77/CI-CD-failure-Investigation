"""Version 1 API surface.

Routers are added here as modules land (auth, repositories, workflows,
investigations, analytics, webhooks). Keeping aggregation in one file makes the
public surface obvious at a glance.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth, organizations, repositories

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(repositories.router)
