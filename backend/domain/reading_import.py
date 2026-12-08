"""Durable, resumable bulk import of onsite voice readings into a revision.

Each import is a job with a fully materialized item ledger. The worker claims
the job once, then commits every batch as its own transaction: an interruption
loses at most the in-flight batch, and a restarted worker skips the items that
were already recorded. Replaying the same import therefore never writes a
trial twice, and the finished result is identical to a single uninterrupted
run (the completed checksum is order-independent content hashing).
"""
import hashlib
import json
import os

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.commands import INTENT, LOCALE

BATCH_SIZE = 200
# Test-only crash injection: READING_IMPORT_FAILPOINT=N makes this worker
# process exit hard (no graceful cleanup) after committing its Nth batch.
_process_batches = 0


class ReadingItem(BaseModel):
    ref: str = Field(pattern=r"^[A-Z0-9-]{3,28}$")
    intent: str = Field(pattern=INTENT)
    locale: str = Field(pattern=LOCALE)
    reader: str = Field(pattern=r"^[A-Z0-9-]{3,28}$")
    words_per_min: float = Field(ge=60, le=260, allow_inf_nan=False)
    noise_db: float = Field(ge=15, le=80, allow_inf_nan=False)
    onset_ms: float = Field(ge=0, le=1500, allow_inf_nan=False)
    repeat_prompt: bool
    understood: bool


class ReadingImportRequest(BaseModel):
    items: list[ReadingItem] = Field(min_length=1, max_length=5000)


def _checksum(rows) -> str:
    content = "\n".join(
        json.dumps(dict(row), sort_keys=True, ensure_ascii=False, default=str)
        for row in sorted(rows, key=lambda r: r["ref"])
    )
    return hashlib.sha256(content.encode()).hexdigest()


def create(conn, revision: str, body: ReadingImportRequest):
    from domain import revisions

    revisions.mutable(conn, revision)  # frozen revisions reject new imports up front
    if len({item.ref for item in body.items}) != len(body.items):
        raise DomainError(409, "Duplicate reading ref inside the import payload")
    row = conn.execute(
        "INSERT INTO reading_imports(revision, expected) VALUES (%s,%s) RETURNING *",
        (revision, len(body.items)),
    ).fetchone()
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO reading_import_items(import_id,item_index,ref) VALUES (%s,%s,%s)",
            [(row["id"], index, item.ref) for index, item in enumerate(body.items)],
        )
    payload = {"import": row["id"], "revision": revision,
               "items": [item.model_dump() for item in body.items]}
    job = conn.execute(
        "INSERT INTO jobs (kind,payload) VALUES ('reading_import',%s) RETURNING id, kind, status",
        (Jsonb(payload),),
    ).fetchone()
    conn.execute("UPDATE reading_imports SET result=%s WHERE id=%s",
                 (Jsonb({"job_id": job["id"]}), row["id"]))
    return {"import_id": row["id"], "job": job, "expected": len(body.items)}


def get(conn, import_id: int):
    row = conn.execute("SELECT * FROM reading_imports WHERE id=%s", (import_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Reading import not found")
    return row


def progress(conn, import_id: int):
    get(conn, import_id)
    return conn.execute(
        "SELECT status, count(*) AS items, "
        "count(*) FILTER (WHERE status='recorded') AS recorded, "
        "count(*) FILTER (WHERE status='rejected') AS rejected, "
        "count(*) FILTER (WHERE status='pending') AS pending "
        "FROM reading_import_items WHERE import_id=%s GROUP BY status",
        (import_id,),
    ).fetchall()


def requeue_stale(conn):
    """Align import headers with jobs whose expired lease was already reclaimed.

    Only imports whose backing job is no longer held by a live worker are
    touched; a job another worker is actively processing stays ``processing``.
    """
    conn.execute(
        "UPDATE reading_imports h SET status='queued' "
        "FROM jobs j WHERE j.kind='reading_import' "
        "AND (j.payload->>'import')::bigint = h.id "
        "AND h.status='processing' AND j.status='queued'"
    )


def _record_batch(conn, revision, batch):
    from domain import revisions, trial_register
    from domain.trial_metrics import Trial

    revisions.mutable(conn, revision)
    command_cache = {}
    outcome = []
    for item in batch:
        key = (item["intent"], item["locale"])
        if key not in command_cache:
            command_cache[key] = conn.execute(
                "SELECT 1 FROM spoken_commands WHERE revision=%s AND intent=%s AND locale=%s",
                (revision, item["intent"], item["locale"]),
            ).fetchone() is not None
        if not command_cache[key]:
            outcome.append((item, "rejected", "command variant not found in this revision", None))
            continue
        existing = conn.execute(
            "SELECT ref FROM kiosk_trials WHERE ref=%s", (item["ref"],)
        ).fetchone()
        if existing is not None:
            # Idempotent replay: the trial already exists, count it without re-inserting.
            outcome.append((item, "recorded", "already present", existing["ref"]))
            continue
        trial = Trial(provenance="onsite", **item)
        saved = trial_register.record(conn, revision, trial)
        outcome.append((item, "recorded", None, saved["ref"]))
    return outcome


def run_batch(conn, payload: dict) -> dict | None:
    """Process one committed batch. Returns None when the ledger is drained."""
    import_id = payload["import"]
    revision = payload["revision"]
    items_by_ref = {item["ref"]: item for item in payload["items"]}
    get(conn, import_id)
    conn.execute(
        "UPDATE reading_imports SET status='processing' WHERE id=%s AND status IN ('queued','processing')",
        (import_id,),
    )
    pending = conn.execute(
        "SELECT id, item_index, ref FROM reading_import_items "
        "WHERE import_id=%s AND status='pending' ORDER BY item_index LIMIT %s FOR UPDATE SKIP LOCKED",
        (import_id, BATCH_SIZE),
    ).fetchall()
    if not pending:
        return None
    batch = [items_by_ref[row["ref"]] for row in pending]
    for item, status, detail, recorded_ref in _record_batch(conn, revision, batch):
        conn.execute(
            "UPDATE reading_import_items SET status=%s, detail=%s, recorded_ref=%s "
            "WHERE import_id=%s AND ref=%s",
            (status, detail, recorded_ref, import_id, item["ref"]),
        )
    global _process_batches
    _process_batches += 1
    return {"import_id": import_id, "processed": len(batch)}


def crash_after_commit_if_failpoint():
    """Test-only hard exit, called only after the batch transaction committed."""
    failpoint = os.environ.get("READING_IMPORT_FAILPOINT")
    if failpoint and _process_batches >= int(failpoint):
        # Simulates SIGKILL / power loss: every committed batch is durable,
        # only work not yet reached is left for the next worker.
        os._exit(2)


def finalize(conn, payload: dict) -> dict:
    import_id = payload["import"]
    revision = payload["revision"]
    get(conn, import_id)
    remaining = conn.execute(
        "SELECT count(*) AS n FROM reading_import_items WHERE import_id=%s AND status='pending'",
        (import_id,),
    ).fetchone()["n"]
    if remaining:
        raise DomainError(409, f"{remaining} reading items still pending")

    recorded_rows = conn.execute(
        "SELECT t.ref,t.revision,t.intent,t.locale,t.reader,t.provenance,t.words_per_min,"
        "t.noise_db,t.onset_ms,t.repeat_prompt,t.understood "
        "FROM kiosk_trials t "
        "JOIN reading_import_items i ON i.recorded_ref=t.ref "
        "WHERE i.import_id=%s ORDER BY t.ref",
        (import_id,),
    ).fetchall()
    rejected = conn.execute(
        "SELECT ref, detail FROM reading_import_items WHERE import_id=%s AND status='rejected' "
        "ORDER BY item_index",
        (import_id,),
    ).fetchall()
    checksum = _checksum(recorded_rows)
    result = {
        "import_id": import_id,
        "revision": revision,
        "recorded": len(recorded_rows),
        "rejected": len(rejected),
        "rejected_items": rejected,
        "checksum": checksum,
    }
    conn.execute(
        "UPDATE reading_imports SET status='completed', result=%s, error=NULL, completed_at=now() "
        "WHERE id=%s",
        (Jsonb(result), import_id),
    )
    return result
