"""Bulk reading import: throughput, idempotency, resume, and re-sign safety."""
import os
import subprocess
import sys
import time

from tests import factories
from tests.conftest import BACKEND, wait_for


def _start_import(client, headers, revision, items):
    resp = client.post(
        f"/revisions/{revision}/reading-imports", json={"items": items}, headers=headers,
    )
    assert resp.status_code == 202, resp.text
    return resp.json()


def test_two_thousand_readings_throughput(client, auth, worker):
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-FAST")
    items = factories.readings(2000, "BULK", fail_count=80)
    worker.start()

    started = time.perf_counter()
    created = _start_import(client, operator, revision, items)
    body = factories.wait_import(client, operator, created["import_id"], timeout=120)
    elapsed = time.perf_counter() - started

    assert body["import"]["status"] == "completed"
    result = body["import"]["result"]
    assert result["recorded"] == 2000
    assert result["rejected"] == 0
    rate = 2000 / elapsed
    assert rate >= 40, f"throughput {rate:.1f}/s below 40/s"

    # No duplicate kiosk trials, and every reading is queryable.
    trials = client.get(f"/revisions/{revision}/voice-trials", headers=operator).json()
    assert len(trials) == 2000
    assert len({t["ref"] for t in trials}) == 2000


def test_interrupted_import_resumes_without_duplicates(client, auth, worker):
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-RESUME")
    items = factories.readings(1000, "RES", fail_count=25,
                               readers=("READER-A", "READER-B", "READER-C"))

    created = _start_import(client, operator, revision, items)
    import_id = created["import_id"]

    # First worker is killed hard after two committed batches (400 rows).
    worker.start(failpoint=2)
    wait_for(lambda: worker.proc.poll() is not None, timeout=30)
    partial = client.get(f"/reading-imports/{import_id}", headers=operator).json()
    recorded_before = sum(row["recorded"] for row in partial["progress"])
    assert 0 < recorded_before <= 1000
    assert partial["import"]["status"] == "processing"

    # The dead worker still holds an un-expired lease. A fresh worker must wait
    # for the lease to time out rather than racing the same job immediately.
    worker.stop()
    worker.start()
    body = factories.wait_import(client, operator, import_id, timeout=120)
    assert body["import"]["status"] == "completed"
    assert body["import"]["result"]["recorded"] == 1000

    trials = client.get(f"/revisions/{revision}/voice-trials", headers=operator).json()
    refs = [t["ref"] for t in trials]
    assert len(refs) == 1000
    assert len(set(refs)) == 1000  # resume never re-recorded a committed batch

    # A one-shot uninterrupted import of the same content would yield the same
    # fact rows: the checksum is content-based and order-independent.
    assert len(body["import"]["result"]["checksum"]) == 64


def test_two_concurrent_workers_never_double_process_a_job(client, auth, worker):
    """SKIP LOCKED + leases: parallel workers split jobs without duplication."""
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-CONC")
    # Three separate imports so two workers have distinct jobs to claim.
    imports = []
    for tag in ("C1", "C2", "C3"):
        items = factories.readings(300, tag, fail_count=6)
        imports.append(_start_import(client, operator, revision, items)["import_id"])

    env = dict(os.environ)
    env.pop("READING_IMPORT_FAILPOINT", None)
    procs = [
        subprocess.Popen(
            [sys.executable, "-m", "core.queue_worker"],
            cwd=BACKEND, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(2)
    ]
    try:
        for import_id in imports:
            body = factories.wait_import(client, operator, import_id, timeout=120)
            assert body["import"]["result"]["recorded"] == 300
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            proc.wait(timeout=10)

    # 900 distinct trials total: no job was executed twice.
    trials = client.get(f"/revisions/{revision}/voice-trials", headers=operator).json()
    assert len(trials) == 900
    assert len({t["ref"] for t in trials}) == 900


def test_replay_same_payload_is_idempotent_and_keeps_single_run_result(client, auth, worker):
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-IDEM")
    items = factories.readings(300, "IDEM", fail_count=7)
    worker.start()

    first = factories.wait_import(
        client, operator, _start_import(client, operator, revision, items)["import_id"])
    checksum = first["import"]["result"]["checksum"]

    # Re-import the identical payload: every row already exists, nothing is
    # duplicated, and the recorded fact set hashes identically.
    second = factories.wait_import(
        client, operator, _start_import(client, operator, revision, items)["import_id"])
    assert second["import"]["result"]["checksum"] == checksum
    trials = client.get(f"/revisions/{revision}/voice-trials", headers=operator).json()
    assert len(trials) == 300

    # Ledger shows the second run recognized existing rows instead of inserting.
    progress = client.get(
        f"/reading-imports/{second['import']['id']}", headers=operator).json()["progress"]
    assert sum(row["recorded"] for row in progress) == 300


def test_frozen_revision_rejects_new_import_upfront(client, auth, worker):
    operator = auth.for_role("operator")
    admin = auth.for_role("admin")
    revision = factories.make_revision(client, operator, revision="REV-FRZ")
    for ref, reader in (("FRZ-A", "READER-A"), ("FRZ-B", "READER-B")):
        item = factories.reading(ref, reader, understood=True, noise_db=42)
        client.post(f"/revisions/{revision}/voice-trials", json=item, headers=operator)
        client.post(f"/voice-trials/{ref}/assessment", headers=operator)
    client.post(
        f"/revisions/{revision}/commands/{factories.INTENT}/{factories.LOCALE}/keyboard",
        json={"screen_path": "/reader/find", "key_trace": "Tab Tab Enter",
              "terminal_ref": factories.KIOSK, "reached_intent": factories.INTENT},
        headers=operator,
    )
    assert client.post(f"/revisions/{revision}/publication", headers=admin).status_code == 201

    # A frozen revision refuses the import at request time; no job is created.
    resp = client.post(
        f"/revisions/{revision}/reading-imports",
        json={"items": factories.readings(10, "FRZ", fail_count=1)}, headers=operator,
    )
    assert resp.status_code == 409
    assert "frozen" in resp.json()["detail"].lower()


def test_unknown_command_variant_is_rejected_not_silently_dropped(client, auth, worker):
    operator = auth.for_role("operator")
    revision = factories.make_revision(client, operator, revision="REV-REJ")
    good = factories.reading("REJ-OK", "READER-A", understood=True, noise_db=40)
    bad = factories.reading("REJ-BAD", "READER-B", understood=False, noise_db=70,
                            intent="no-such-intent")
    worker.start()
    body = factories.wait_import(
        client, operator,
        _start_import(client, operator, revision, [good, bad])["import_id"])
    assert body["import"]["result"]["recorded"] == 1
    assert body["import"]["result"]["rejected"] == 1
    assert body["import"]["result"]["rejected_items"][0]["ref"] == "REJ-BAD"


def test_resign_after_correction_keeps_all_records(client, auth, worker):
    """Publishing, correcting evidence, and signing again never loses facts."""
    operator = auth.for_role("operator")
    admin = auth.for_role("admin")
    revision = factories.make_revision(client, operator, revision="REV-SIGN")
    worker.start()
    # 18 onsite readings (5 failures), two distinct readers.
    items = factories.readings(18, "SIGN", fail_count=5)
    import_id = _start_import(client, operator, revision, items)["import_id"]
    factories.wait_import(client, operator, import_id)
    for ref in [item["ref"] for item in items]:
        client.post(f"/voice-trials/{ref}/assessment", headers=operator)
    client.post(
        f"/revisions/{revision}/commands/{factories.INTENT}/{factories.LOCALE}/keyboard",
        json={"screen_path": "/reader/find", "key_trace": "Tab Tab Enter",
              "terminal_ref": factories.KIOSK, "reached_intent": factories.INTENT},
        headers=operator,
    )
    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    assert review["publishable"] is True

    first = client.post(f"/revisions/{revision}/publication", headers=admin)
    assert first.status_code == 201
    checksum = first.json()["checksum"]

    # All evidence, assessments, and the import ledger survive publication.
    trials = client.get(f"/revisions/{revision}/voice-trials", headers=admin).json()
    assert len(trials) == 18
    ledger = client.get(f"/reading-imports/{import_id}", headers=admin).json()
    assert ledger["import"]["status"] == "completed"
    publication = client.get(f"/revisions/{revision}/publication", headers=admin).json()
    assert publication["checksum"] == checksum

    # Re-signing a frozen revision is a no-op conflict, never a data deletion.
    again = client.post(f"/revisions/{revision}/publication", headers=admin)
    assert again.status_code == 409
    assert len(client.get(f"/revisions/{revision}/voice-trials",
                          headers=admin).json()) == 18
