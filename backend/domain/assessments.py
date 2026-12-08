"""Bind an explainable calibration result to one exactly identified kiosk trial.

Assessment creation is idempotent: the same trial can be submitted repeatedly
(including retried jobs) without producing duplicate calibration rows.
"""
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


def ensure(conn, ref):
    trial_register.detail(conn, ref)
    existing = conn.execute(
        "SELECT * FROM trial_assessments WHERE trial=%s ORDER BY id LIMIT 1", (ref,)
    ).fetchone()
    if existing is not None:
        return existing
    return evaluate(conn, ref)


def get(conn, ident):
    row = conn.execute("SELECT * FROM trial_assessments WHERE id=%s", (ident,)).fetchone()
    if row is None:
        raise DomainError(404, "Voice trial assessment not found")
    return row
