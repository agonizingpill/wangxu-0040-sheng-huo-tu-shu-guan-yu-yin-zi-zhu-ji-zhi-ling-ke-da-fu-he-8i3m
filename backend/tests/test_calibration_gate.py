"""Calibration gate: predicted failure count vs actual unreadable readings.

The daily review must explain the discrepancy between the risk model's call and
the ground truth from onsite readings, and publication is blocked when the two
counts differ by more than one.
"""
from tests import factories


def _score_all(client, headers, refs):
    for ref in refs:
        resp = client.post(f"/voice-trials/{ref}/assessment", headers=headers)
        assert resp.status_code == 201, resp.text


def test_predicted_and_actual_failure_counts_match_within_one(client, auth):
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-CAL")
    # 18 fresh onsite records: 5 genuinely unreadable at 72 dB, 13 successful.
    items = factories.readings(18, "FIELD", fail_count=5)
    for item in items:
        resp = client.post(f"/revisions/{revision}/voice-trials", json=item, headers=operator)
        assert resp.status_code == 201, resp.text
    _score_all(client, operator, [item["ref"] for item in items])

    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    assert review["onsite_readings"] == 18
    assert review["actual_failures"]["count"] == 5
    assert len(review["actual_failures"]["refs"]) == 5
    assert review["predicted_failures"]["unscored_readings"] == 0
    gap = review["failure_count_gap"]
    assert gap <= 1, review
    assert review["calibration_gate_ok"] is True


def test_calibration_gate_blocks_publication_when_gap_exceeds_one(client, auth):
    operator = auth.for_role("operator")
    admin = auth.for_role("admin")
    revision = factories.make_revision(client, operator, revision="REV-GAP")
    # Five actual failures, but only the successes get calibrated: the model
    # predicts zero failures, producing a gap of five.
    items = factories.readings(18, "GAP", fail_count=5)
    for item in items:
        client.post(f"/revisions/{revision}/voice-trials", json=item, headers=operator)
    successes = [item["ref"] for item in items if item["understood"]]
    _score_all(client, operator, successes)

    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    assert review["actual_failures"]["count"] == 5
    assert review["predicted_failures"]["count"] == 0
    assert review["predicted_failures"]["unscored_readings"] == 5
    assert review["calibration_gate_ok"] is False
    assert review["failure_count_gap"] == 5

    # Satisfy the evidence gate (two readers + keyboard) but the calibration
    # gate must still refuse publication.
    client.post(
        f"/revisions/{revision}/commands/{factories.INTENT}/{factories.LOCALE}/keyboard",
        json={"screen_path": "/reader/find", "key_trace": "Tab Tab Enter",
              "terminal_ref": factories.KIOSK, "reached_intent": factories.INTENT},
        headers=operator,
    )
    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    assert review["evidence_gate_ok"] is True
    assert review["publishable"] is False
    blocked = client.post(f"/revisions/{revision}/publication", headers=admin)
    assert blocked.status_code == 409
    assert "Calibration mismatch" in blocked.json()["detail"]


def test_job_failures_are_not_counted_as_unreadable_readings(client, auth, worker):
    """A failed risk job is an operational event, not a failed voice trial."""
    worker.start()
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-OPF")
    item = factories.reading("OPF-001", "READER-A", understood=True, noise_db=44,
                             locale="en-GB")
    # Register a British English command so the trial is valid, while no en-GB
    # training history exists: the calibration job fails on the 24-sample rule.
    client.post(f"/revisions/{revision}/commands", json={
        "intent": factories.INTENT, "locale": "en-GB",
        "spoken_text": "help me find a book", "mandatory": False,
    }, headers=operator)
    client.post(f"/revisions/{revision}/voice-trials", json=item, headers=operator)
    queued = client.post("/voice-trials/OPF-001/risk", headers=operator)
    assert queued.status_code == 202
    job = factories.wait_job(client, operator, queued.json()["id"])
    assert job["status"] == "failed"
    assert "24 comparable trials" in job["error"]

    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    assert review["actual_failures"]["count"] == 0
    assert review["onsite_readings"] == 1
    assert review["predicted_failures"]["unscored_readings"] == 1
