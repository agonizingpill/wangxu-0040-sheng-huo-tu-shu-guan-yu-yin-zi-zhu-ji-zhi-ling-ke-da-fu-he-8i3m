"""Intents and locale constraints attached to a kiosk firmware revision."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain import revisions

LOCALE = r"^[a-z]{2}-[A-Z]{2}$"
INTENT = r"^[a-z][a-z0-9_-]{2,32}$"


class Command(BaseModel):
    intent: str = Field(pattern=INTENT)
    locale: str = Field(pattern=LOCALE)
    spoken_text: str = Field(min_length=3, max_length=100)
    mandatory: bool


def add(conn, revision, body):
    current = revisions.mutable(conn, revision)
    kiosk = conn.execute("SELECT languages FROM kiosks WHERE code=%s", (current["kiosk"],)).fetchone()
    if body.locale not in kiosk["languages"]:
        raise DomainError(409, "Locale is outside this kiosk speech contract")
    return conn.execute(
        "INSERT INTO spoken_commands(revision,intent,locale,spoken_text,mandatory) VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (revision, body.intent, body.locale, body.spoken_text, body.mandatory),
    ).fetchone()


def detail(conn, revision, intent, locale):
    row = conn.execute(
        "SELECT * FROM spoken_commands WHERE revision=%s AND intent=%s AND locale=%s",
        (revision, intent, locale),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Kiosk command variant not found")
    return row
