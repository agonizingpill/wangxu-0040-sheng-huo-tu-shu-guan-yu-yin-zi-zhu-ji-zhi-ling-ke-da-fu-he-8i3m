"""Run one durable accessibility assessment."""
from core.errors import DomainError
from domain.assessments import evaluate


def run(conn, kind, payload):
    if kind == "assess_voice":
        return evaluate(conn, payload["trial"])
    raise DomainError(422, "Unrecognized kiosk task")
