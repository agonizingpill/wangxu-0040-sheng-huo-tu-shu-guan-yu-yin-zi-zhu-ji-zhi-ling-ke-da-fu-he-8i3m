"""Read-only revision readiness review used for the daily publication list."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import review

router = APIRouter(tags=["Revision review"])


@router.get("/revisions/{revision}/review")
def revision_review(revision: str, _actor=Depends(allow())):
    with transaction() as conn:
        return review.summary(conn, revision)
