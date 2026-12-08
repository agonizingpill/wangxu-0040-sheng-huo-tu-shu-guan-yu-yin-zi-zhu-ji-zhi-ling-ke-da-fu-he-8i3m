"""Revision readiness review against the 08:30 publication contract.

Two independent gates are evaluated from the immutable evidence tables:

1. Evidence gate: every mandatory command variant has two *distinct* successful
   onsite readers (each with a calibration assessment) and one keyboard path
   verified to reach the same intent on the same kiosk.
2. Calibration gate: the number of failures predicted by the L1 risk model
   (risk >= 0.5 on scored onsite readings) differs from the actual unreadable
   reading count by at most one.

The summary is computed from facts only, so it never mistakes worker/job
failures for unreadable voice trials: the actual failure detail is strictly
``provenance='onsite' AND understood=false``.
"""
from core.errors import DomainError
from domain import publication_policy, revisions

RISK_PREDICT_FAILURE = 0.5
MAX_FAILURE_GAP = 1


def _onsite_trials(conn, revision):
    return conn.execute(
        "SELECT t.ref,t.intent,t.locale,t.reader,t.understood,"
        "a.id AS assessment_id, a.result->>'risk' AS risk "
        "FROM kiosk_trials t LEFT JOIN trial_assessments a ON a.trial=t.ref "
        "WHERE t.revision=%s AND t.provenance='onsite' ORDER BY t.ref",
        (revision,),
    ).fetchall()


def summary(conn, revision: str) -> dict:
    revisions.get(conn, revision)
    commands = conn.execute(
        "SELECT * FROM spoken_commands WHERE revision=%s ORDER BY intent,locale", (revision,)
    ).fetchall()
    trials = _onsite_trials(conn, revision)

    actual = [row for row in trials if not row["understood"]]
    scored = [row for row in trials if row["risk"] is not None]
    predicted = [row for row in scored if float(row["risk"]) >= RISK_PREDICT_FAILURE]
    failure_gap = abs(len(predicted) - len(actual))

    command_checks = []
    evidence_ready = True
    for command in commands:
        readers = publication_policy.successful_onsite_readers(conn, revision, command)
        keyboard = publication_policy.keyboard_alternative(conn, revision, command)
        gaps = publication_policy.mandatory_gaps(conn, revision, command)
        if gaps:
            evidence_ready = False
        command_checks.append({
            "intent": command["intent"],
            "locale": command["locale"],
            "mandatory": command["mandatory"],
            "distinct_successful_readers": [row["reader"] for row in readers],
            "keyboard": keyboard,
            "gaps": gaps,
        })

    return {
        "revision": revision,
        "onsite_readings": len(trials),
        "actual_failures": {
            "count": len(actual),
            "refs": [row["ref"] for row in actual],
        },
        "predicted_failures": {
            "count": len(predicted),
            "risk_gate": RISK_PREDICT_FAILURE,
            "refs": [row["ref"] for row in predicted],
            "unscored_readings": len(trials) - len(scored),
        },
        "failure_count_gap": failure_gap,
        "calibration_gate_ok": failure_gap <= MAX_FAILURE_GAP,
        "evidence_gate_ok": evidence_ready,
        "commands": command_checks,
        "publishable": evidence_ready and failure_gap <= MAX_FAILURE_GAP,
    }


def gate(conn, revision: str) -> dict:
    report = summary(conn, revision)
    if not report["evidence_gate_ok"]:
        missing = [
            f"{row['intent']}/{row['locale']}: {', '.join(row['gaps'])}"
            for row in report["commands"] if row["gaps"]
        ]
        raise DomainError(409, "Mandatory evidence incomplete; " + "; ".join(missing))
    if not report["calibration_gate_ok"]:
        raise DomainError(
            409,
            f"Calibration mismatch: predicted {report['predicted_failures']['count']} failures "
            f"but {report['actual_failures']['count']} readings actually failed "
            f"(gap {report['failure_count_gap']} > {MAX_FAILURE_GAP})",
        )
    return report
