"""Append evidence with locale, reader, and production provenance."""
from core.errors import DomainError
from domain import commands, revisions


def detail(conn, code):
    row = conn.execute("SELECT * FROM kiosk_trials WHERE ref=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Kiosk trial not found")
    return row


def record(conn, revision, trial):
    revisions.mutable(conn, revision)
    commands.detail(conn, revision, trial.intent, trial.locale)
    return conn.execute(
        "INSERT INTO kiosk_trials (ref,revision,intent,locale,reader,provenance,words_per_min,"
        "noise_db,onset_ms,repeat_prompt,understood) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (trial.ref, revision, trial.intent, trial.locale, trial.reader, trial.provenance,
         trial.words_per_min, trial.noise_db, trial.onset_ms, trial.repeat_prompt, trial.understood),
    ).fetchone()


def reference(conn, item):
    return conn.execute(
        "INSERT INTO training_trials (ref,locale,words_per_min,noise_db,onset_ms,repeat_prompt,understood) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (item.ref, item.locale, item.words_per_min, item.noise_db, item.onset_ms, item.repeat_prompt, item.understood),
    ).fetchone()
