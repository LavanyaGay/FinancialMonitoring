"""Aggregates all v1 routers under a single prefix."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import alerts, auth, customers, health, transactions

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(alerts.router)
api_router.include_router(customers.router)
api_router.include_router(transactions.router)
