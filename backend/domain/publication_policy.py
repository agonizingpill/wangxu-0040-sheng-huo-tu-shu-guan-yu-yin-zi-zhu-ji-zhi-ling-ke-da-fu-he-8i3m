"""Require real demonstrations and a reachable alternative for every required locale intent."""
from core.errors import DomainError


def successful_onsite_readers(conn, revision, command):
    """Distinct successful onsite readers, each with at least one assessed trial."""
    keys = revision, command["intent"], command["locale"]
    return conn.execute(
        "SELECT DISTINCT ON(t.reader) t.reader,t.ref,a.id AS assessment, a.result->>'risk' AS risk "
        "FROM kiosk_trials t JOIN trial_assessments a ON a.trial=t.ref "
        "WHERE (t.revision,t.intent,t.locale)=(%s,%s,%s) AND t.provenance='onsite' AND t.understood "
        "ORDER BY t.reader,a.id DESC", keys,
    ).fetchall()


def keyboard_alternative(conn, revision, command):
    return conn.execute(
        "SELECT screen_path,key_trace,terminal_ref,verified_by FROM keyboard_equivalents "
        "WHERE (revision,intent,locale)=(%s,%s,%s)",
        (revision, command["intent"], command["locale"]),
    ).fetchone()


def mandatory_gaps(conn, revision, command):
    """Return the unmet requirements for a mandatory command variant (empty list = ready)."""
    if not command["mandatory"]:
        return []
    gaps = []
    if len(successful_onsite_readers(conn, revision, command)) < 2:
        gaps.append("needs two distinct successful onsite reader trials")
    if keyboard_alternative(conn, revision, command) is None:
        gaps.append("needs a proven keyboard alternative")
    return gaps


def evidence(conn, revision, command):
    trials = successful_onsite_readers(conn, revision, command)
    shortcut = keyboard_alternative(conn, revision, command)
    for gap in mandatory_gaps(conn, revision, command):
        raise DomainError(409, f"{command['intent']} {gap}")
    return {
        "intent": command["intent"], "locale": command["locale"], "spoken_text": command["spoken_text"],
        "mandatory": command["mandatory"], "assessed_trials": trials, "keyboard": shortcut,
    }
