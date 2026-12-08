import logging
import os
import signal
import threading
import time
import uuid

from psycopg.types.json import Jsonb

from core.db import transaction
from core.errors import DomainError
from core.readiness import heartbeat
from domain import reading_import
from domain.tasks import run, run_stream, mark_import_failed, STREAMING

log = logging.getLogger(__name__)
stop = threading.Event()

# A lease that has not been refreshed for this long means its worker died.
LEASE_TIMEOUT_SECONDS = int(os.environ.get("WORKER_LEASE_TIMEOUT", "30"))
LEASE_REFRESH_SECONDS = max(1, LEASE_TIMEOUT_SECONDS // 3)
WORKER_ID = f"worker-{uuid.uuid4().hex[:12]}"


def publish_heartbeat():
    while not stop.is_set():
        try:
            heartbeat()
        except Exception:
            log.exception("Cannot update heartbeat")
        stop.wait(3)


def _reclaim_expired(conn):
    # Only reclaim leases whose owner has clearly died (no refresh within the
    # timeout). A live worker's in-flight job is never touched, so two workers
    # cannot execute the same job concurrently.
    conn.execute(
        "UPDATE jobs SET status='queued', lease_owner=NULL, leased_at=NULL "
        "WHERE status='processing' AND leased_at < now() - (%s || ' seconds')::interval",
        (str(LEASE_TIMEOUT_SECONDS),),
    )
    reading_import.requeue_stale(conn)


def _claim(conn):
    _reclaim_expired(conn)
    return conn.execute(
        "SELECT id, kind, payload FROM jobs WHERE status='queued' "
        "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
    ).fetchone()


def _lease_loop(job_id, lease_stop):
    while not lease_stop.wait(LEASE_REFRESH_SECONDS):
        try:
            with transaction() as conn:
                conn.execute(
                    "UPDATE jobs SET leased_at=now() WHERE id=%s AND lease_owner=%s",
                    (job_id, WORKER_ID),
                )
        except Exception:
            log.exception("Lease refresh failed for job %s", job_id)


def _release(job_id):
    with transaction() as conn:
        conn.execute(
            "UPDATE jobs SET lease_owner=NULL, leased_at=NULL WHERE id=%s AND lease_owner=%s",
            (job_id, WORKER_ID),
        )


def perform_one() -> bool:
    with transaction() as conn:
        job = _claim(conn)
        if job is None:
            return False
        conn.execute(
            "UPDATE jobs SET status='processing', lease_owner=%s, leased_at=now() WHERE id=%s",
            (WORKER_ID, job["id"]),
        )

    kind, payload = job["kind"], job["payload"]
    lease_stop = threading.Event()
    lease_thread = threading.Thread(
        target=_lease_loop, args=(job["id"], lease_stop), daemon=True,
    )
    lease_thread.start()
    try:
        if kind in STREAMING:
            result = run_stream(kind, payload)
        else:
            with transaction() as conn:
                with conn.transaction():
                    result = run(conn, kind, payload)
        with transaction() as conn:
            conn.execute(
                "UPDATE jobs SET status='succeeded', result=%s, error=NULL, "
                "completed_at=now(), lease_owner=NULL, leased_at=NULL WHERE id=%s",
                (Jsonb(result), job["id"]),
            )
    except DomainError as exc:
        log.warning("Job %s rejected: %s", job["id"], exc.detail)
        with transaction() as conn:
            conn.execute(
                "UPDATE jobs SET status='failed', error=%s, completed_at=now(), "
                "lease_owner=NULL, leased_at=NULL WHERE id=%s",
                (exc.detail, job["id"]),
            )
        mark_import_failed(payload, exc.detail)
    except Exception:
        # Interruption / transient failure: another worker may reclaim this job
        # only once the un-refreshed lease expires, never while we are alive.
        log.exception("Job %s interrupted; it becomes resumable after the lease expires",
                      job["id"])
        with transaction() as conn:
            conn.execute("UPDATE jobs SET status='queued' WHERE id=%s", (job["id"],))
    finally:
        lease_stop.set()
        lease_thread.join(timeout=2)
    return True


def main():
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    logging.basicConfig(level=logging.INFO)
    with transaction() as conn:
        conn.execute("SELECT 1 FROM jobs LIMIT 1")
        _reclaim_expired(conn)
    threading.Thread(target=publish_heartbeat, daemon=True).start()
    while not stop.is_set():
        try:
            if not perform_one():
                stop.wait(0.25)
        except Exception:
            log.exception("Worker could not transact")
            time.sleep(1)


if __name__ == "__main__":
    main()
