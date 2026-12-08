"""Durable task dispatch.

Simple tasks run in one transaction. Streaming tasks (bulk reading imports)
commit each batch in its own transaction so that an interruption only loses
the in-flight batch and a restart resumes from the durable ledger.
"""
from core.db import transaction
from core.errors import DomainError
from domain import assessments, reading_import

STREAMING = {"reading_import"}


def run(conn, kind, payload):
    if kind == "assess_voice":
        return assessments.ensure(conn, payload["trial"])
    if kind in STREAMING:
        raise DomainError(422, "Streaming task must be driven by the worker")
    raise DomainError(422, "Unrecognized kiosk task")


def run_stream(kind, payload):
    if kind != "reading_import":
        raise DomainError(422, "Unrecognized streaming kiosk task")
    while True:
        with transaction() as conn:
            part = reading_import.run_batch(conn, payload)
        if part is None:
            break
        # The batch transaction above has fully committed before any crash,
        # so resume can never re-record its rows.
        reading_import.crash_after_commit_if_failpoint()
    with transaction() as conn:
        return reading_import.finalize(conn, payload)


def mark_import_failed(payload, error):
    if payload.get("import") is None:
        return
    with transaction() as conn:
        conn.execute(
            "UPDATE reading_imports SET status='failed', error=%s WHERE id=%s",
            (error, payload["import"]),
        )
