"""Compose kiosk contract and field acceptance APIs."""
from fastapi import APIRouter

from domain import (
    publication_routes,
    reading_routes,
    review_routes,
    revision_routes,
    trial_routes,
)

router = APIRouter()
for group in (revision_routes, trial_routes, reading_routes, review_routes, publication_routes):
    router.include_router(group.router)
