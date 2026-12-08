"""Bind an explainable calibration result to one exactly identified kiosk trial."""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import sparse_failure, trial_register


def evaluate(conn, ref):
    trial = trial_register.detail(conn, ref)
    history = conn.execute("SELECT * FROM training_trials WHERE locale=%s ORDER BY ref", (trial["locale"],)).fetchall()
    result = sparse_failure.analyze(trial, history)
    return conn.execute(
        "INSERT INTO trial_assessments(trial,result) VALUES(%s,%s) RETURNING *",
        (ref, Jsonb(result)),
    ).fetchone()


def get(conn, ident):
    row = conn.execute("SELECT * FROM trial_assessments WHERE id=%s", (ident,)).fetchone()
    if row is None:
        raise DomainError(404, "Voice trial assessment not found")
    return row
