"""Require real demonstrations and a reachable alternative for every required locale intent."""
from core.errors import DomainError


def evidence(conn, revision, command):
    keys = revision, command["intent"], command["locale"]
    trials = conn.execute(
        "SELECT DISTINCT ON(t.reader) t.reader,t.ref,a.id AS assessment, a.result->>'risk' AS risk "
        "FROM kiosk_trials t JOIN trial_assessments a ON a.trial=t.ref "
        "WHERE (t.revision,t.intent,t.locale)=(%s,%s,%s) AND t.provenance='onsite' AND t.understood "
        "ORDER BY t.reader,a.id DESC", keys,
    ).fetchall()
    shortcut = conn.execute(
        "SELECT screen_path,key_trace,terminal_ref,verified_by FROM keyboard_equivalents "
        "WHERE (revision,intent,locale)=(%s,%s,%s)",
        keys,
    ).fetchone()
    if command["mandatory"] and len(trials) < 2:
        raise DomainError(409, f"{command['intent']} needs two distinct successful onsite reader trials")
    if command["mandatory"] and shortcut is None:
        raise DomainError(409, f"{command['intent']} needs a proven keyboard alternative")
    return {
        "intent": command["intent"], "locale": command["locale"], "spoken_text": command["spoken_text"],
        "mandatory": command["mandatory"], "assessed_trials": trials, "keyboard": shortcut,
    }
