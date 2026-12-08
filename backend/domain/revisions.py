"""Access a kiosk and its immutable-after-publication revisions."""
from pydantic import BaseModel, Field

from core.errors import DomainError


class Revision(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{2,25}$")
    kiosk: str = Field(pattern=r"^[A-Z0-9-]{3,26}$")
    version_label: str = Field(min_length=2, max_length=40)


def get(conn, code, *, lock=False):
    sql = "SELECT * FROM voice_revisions WHERE code=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Voice revision not found")
    return row


def mutable(conn, code):
    row = get(conn, code, lock=True)
    if row["stage"] != "draft":
        raise DomainError(409, "Published kiosk revision is frozen")
    return row


def add(conn, body, preparer):
    return conn.execute(
        "INSERT INTO voice_revisions(code,kiosk,version_label,prepared_by) VALUES(%s,%s,%s,%s) RETURNING *",
        (body.code, body.kiosk, body.version_label, preparer),
    ).fetchone()
