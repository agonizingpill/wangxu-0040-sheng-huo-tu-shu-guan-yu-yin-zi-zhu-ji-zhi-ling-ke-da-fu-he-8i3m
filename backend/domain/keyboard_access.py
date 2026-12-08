"""Record accessible keyboard paths that reach the exact same command."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain import commands, revisions


class Equivalent(BaseModel):
    screen_path: str = Field(pattern=r"^/[a-z0-9/-]{2,80}$")
    key_trace: str = Field(pattern=r"^(Tab|Enter|Space)( (Tab|Enter|Space)){1,12}$")
    terminal_ref: str = Field(pattern=r"^[A-Z0-9-]{3,26}$")
    reached_intent: str = Field(pattern=commands.INTENT)


def attest(conn, revision, intent, locale, data, actor):
    spec = revisions.mutable(conn, revision)
    commands.detail(conn, revision, intent, locale)
    if data.terminal_ref != spec["kiosk"] or data.reached_intent != intent:
        raise DomainError(409, "Keyboard path must reach the same intent on the actual kiosk")
    return conn.execute(
        "INSERT INTO keyboard_equivalents(revision,intent,locale,screen_path,key_trace,terminal_ref,verified_by) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(revision,intent,locale) DO UPDATE SET "
        "screen_path=EXCLUDED.screen_path,key_trace=EXCLUDED.key_trace,terminal_ref=EXCLUDED.terminal_ref,"
        "verified_by=EXCLUDED.verified_by RETURNING *",
        (revision, intent, locale, data.screen_path, data.key_trace, data.terminal_ref, actor),
    ).fetchone()
