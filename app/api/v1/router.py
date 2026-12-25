"""Aggregates all v1 routers under a single prefix."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import health, transactions

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(transactions.router)
