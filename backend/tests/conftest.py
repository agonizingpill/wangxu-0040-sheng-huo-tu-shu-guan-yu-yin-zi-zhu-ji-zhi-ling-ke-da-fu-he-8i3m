"""Pytest fixtures: isolated PostgreSQL database, API client, real worker.

The test database is created once per session and reset between tests with a
single TRUNCATE + re-seed (much faster than dropping the database). The worker
runs the real ``core.queue_worker`` entrypoint in a subprocess; an environment
failpoint lets a test hard-kill it mid-import to prove resume semantics.
"""
import os
import subprocess
import sys
import time

import psycopg
import pytest

os.environ.setdefault("DATABASE_URL", "postgresql://wangxu@127.0.0.1:18119/wangxu")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:16379/0")
os.environ.setdefault("JWT_SECRET", "local-demo-change-this-jwt-key-at-deployment")
os.environ.setdefault("PROJECT_ID", "wangxu-0040-test")
os.environ.setdefault("SEED_DEMO", "false")
# Short lease so a hard-killed failpoint worker is reclaimed quickly in tests.
os.environ.setdefault("WORKER_LEASE_TIMEOUT", "3")

BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TEST_DSN = "postgresql://wangxu@127.0.0.1:18119/wangxu_test"
ADMIN_DSN = os.environ["DATABASE_URL"]

# PIDs of workers spawned by this test process. Failpoint orphans (os._exit)
# are not removed until reaped by the next start.
_managed_worker_pids: set[int] = set()


def _is_worker(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            argv = handle.read().split(b"\0")
    except (ProcessLookupError, FileNotFoundError):
        return False
    return len(argv) > 2 and argv[1] == b"-m" and argv[2] == b"core.queue_worker"


def _kill_orphan_workers():
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        if pid in _managed_worker_pids or pid == os.getpid() or not _is_worker(pid):
            continue
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            pass
    time.sleep(0.15)


def _create_database():
    _kill_orphan_workers()
    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS wangxu_test WITH (FORCE)")
        conn.execute("CREATE DATABASE wangxu_test")
    os.environ["DATABASE_URL"] = TEST_DSN
    sys.path.insert(0, BACKEND)
    from core.bootstrap import migrate  # noqa: PLC0415

    migrate()


def _reset_data():
    # Wipe every business/job row but keep the migrated schema. The worker has
    # no in-memory state that could outlive this reset.
    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        conn.execute(
            "TRUNCATE TABLE users, kiosks, voice_revisions, spoken_commands, "
            "training_trials, kiosk_trials, trial_assessments, keyboard_equivalents, "
            "voice_publications, jobs, reading_imports, reading_import_items, "
            "audit_events RESTART IDENTITY CASCADE"
        )
    from scripts.seed_demo import demo  # noqa: PLC0415

    demo()


_create_database()


@pytest.fixture(autouse=True)
def _isolated_data():
    _kill_orphan_workers()
    _reset_data()
    yield


@pytest.fixture(scope="session")
def client():
    from starlette.testclient import TestClient  # noqa: PLC0415
    from main import app  # noqa: PLC0415

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def token_factory(client):
    def make(role):
        resp = client.post("/auth/login", json={
            "username": role,
            "password": f"{role}-wangxu-demo",
        })
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]

    return make


@pytest.fixture()
def auth(token_factory):
    class Headers:
        def __init__(self):
            self._tokens = {}

        def for_role(self, role):
            if role not in self._tokens:
                self._tokens[role] = token_factory(role)
            return {"Authorization": f"Bearer {self._tokens[role]}"}

    return Headers()


@pytest.fixture()
def worker():
    class WorkerHandle:
        def __init__(self):
            self.env = dict(os.environ)
            self.proc = None

        def start(self, failpoint=None):
            self.stop()
            _kill_orphan_workers()
            env = dict(self.env)
            env.pop("READING_IMPORT_FAILPOINT", None)
            if failpoint:
                env["READING_IMPORT_FAILPOINT"] = str(failpoint)
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "core.queue_worker"],
                cwd=BACKEND, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )
            _managed_worker_pids.add(self.proc.pid)
            return self.proc

        def stop(self):
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
            if self.proc is not None:
                _managed_worker_pids.discard(self.proc.pid)
            self.proc = None

    handle = WorkerHandle()
    yield handle
    handle.stop()


def wait_for(predicate, timeout=30.0, interval=0.1):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met within {timeout}s; last={last!r}")
