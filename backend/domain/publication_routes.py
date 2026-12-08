"""Record keyboard equivalence and issue kiosk accessibility publication."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import assessments, keyboard_access, manifest

router = APIRouter(tags=["Accessibility publication"])


@router.get("/voice-assessments/{ident}")
def assessment(ident: int, _actor=Depends(allow())):
    with transaction() as conn:
        return assessments.get(conn, ident)


@router.post("/revisions/{revision}/commands/{intent}/{locale}/keyboard")
def keyboard(revision: str, intent: str, locale: str, body: keyboard_access.Equivalent,
             actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return keyboard_access.attest(conn, revision, intent, locale, body, actor["username"])


@router.post("/revisions/{revision}/publication", status_code=201)
def sign(revision: str, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return manifest.sign(conn, revision, actor["username"])


@router.get("/revisions/{revision}/publication")
def publication(revision: str, _actor=Depends(allow())):
    with transaction() as conn:
        return manifest.detail(conn, revision)
