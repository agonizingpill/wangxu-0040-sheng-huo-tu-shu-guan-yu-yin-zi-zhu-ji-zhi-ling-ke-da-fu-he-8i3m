"""Record kiosk-read trials and submit one to the failure-risk worker."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain import assessments, revisions, trial_register
from domain.trial_metrics import HistoricalTrial, Trial

router = APIRouter(tags=["Voice evidence"])


@router.post("/voice-history", status_code=201)
def add_history(body: HistoricalTrial, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return trial_register.reference(conn, body)


@router.post("/revisions/{revision}/voice-trials", status_code=201)
def add_trial(revision: str, body: Trial, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return trial_register.record(conn, revision, body)


@router.get("/revisions/{revision}/voice-trials")
def list_trials(revision: str, _actor=Depends(allow())):
    with transaction() as conn:
        revisions.get(conn, revision)
        return conn.execute("SELECT * FROM kiosk_trials WHERE revision=%s ORDER BY ref", (revision,)).fetchall()


@router.post("/voice-trials/{ref}/risk", status_code=202)
def queue(ref: str, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        trial_register.detail(conn, ref)
        return enqueue(conn, "assess_voice", {"trial": ref})


@router.post("/voice-trials/{ref}/assessment", status_code=201)
def assess(ref: str, _actor=Depends(allow("operator", "admin"))):
    """Idempotent calibration: repeated calls return the same assessment row."""
    with transaction() as conn:
        return assessments.ensure(conn, ref)
