"""Freeze a publication containing the real trial and alternate-path references."""
from hashlib import sha256
import json

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import publication_policy, review, revisions


def sign(conn, code, actor):
    revision = revisions.mutable(conn, code)
    if revision["prepared_by"] == actor:
        raise DomainError(409, "Publication needs an independent accessibility reviewer")
    commands = conn.execute(
        "SELECT * FROM spoken_commands WHERE revision=%s ORDER BY intent,locale", (code,),
    ).fetchall()
    if not any(row["mandatory"] for row in commands):
        raise DomainError(409, "At least one mandatory accessible kiosk intent is required")
    # Publication is refused unless every mandatory gate and the calibration
    # gap gate pass; the immutable evidence rows themselves are never modified.
    review.gate(conn, code)
    snapshot = [publication_policy.evidence(conn, code, row) for row in commands]
    digest = sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    conn.execute("UPDATE voice_revisions SET stage='published' WHERE code=%s", (code,))
    return conn.execute(
        "INSERT INTO voice_publications(revision,snapshot,checksum,signed_by) VALUES(%s,%s,%s,%s) RETURNING *",
        (code, Jsonb(snapshot), digest, actor),
    ).fetchone()


def detail(conn, code):
    row = conn.execute("SELECT * FROM voice_publications WHERE revision=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Kiosk accessibility publication missing")
    return row
