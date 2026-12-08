"""Standalone throughput/resume benchmark against an isolated local database."""
import os
import subprocess
import sys
import time

import psycopg

BACKEND = "/workspace/backend"
sys.path.insert(0, BACKEND)
os.environ.update({
    "DATABASE_URL": "postgresql://wangxu@127.0.0.1:18119/wangxu_bench",
    "REDIS_URL": "redis://127.0.0.1:16379/0",
    "JWT_SECRET": "local-demo-change-this-jwt-key-at-deployment",
    "PROJECT_ID": "wangxu-0040-bench",
    "SEED_DEMO": "false",
})

with psycopg.connect("postgresql://wangxu@127.0.0.1:18119/postgres", autocommit=True) as conn:
    conn.execute("DROP DATABASE IF EXISTS wangxu_bench WITH (FORCE)")
    conn.execute("CREATE DATABASE wangxu_bench")

from core.bootstrap import migrate  # noqa: E402
from main import app  # noqa: E402
from scripts.seed_demo import demo  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

migrate()
demo()


def readings(count, prefix, fail_count):
    out = []
    for i in range(count):
        failed = i < fail_count
        out.append({
            "ref": f"{prefix}-{i:04d}", "intent": "find-book", "locale": "zh-CN",
            "reader": ("READER-A", "READER-B")[i % 2], "provenance": "onsite",
            "words_per_min": 110 + (i % 60), "noise_db": 72 if failed else 42 + (i % 6),
            "onset_ms": 250 + (i % 250), "repeat_prompt": i % 11 == 0,
            "understood": not failed,
        })
    return out


def start_worker(failpoint=None):
    env = dict(os.environ)
    if failpoint:
        env["READING_IMPORT_FAILPOINT"] = str(failpoint)
    return subprocess.Popen(
        [sys.executable, "-m", "core.queue_worker"], cwd=BACKEND, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def wait_status(client, headers, import_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/reading-imports/{import_id}", headers=headers).json()
        if body["import"]["status"] == "completed":
            return body
        time.sleep(0.1)
    raise RuntimeError("import did not complete")


with TestClient(app) as client:
    token = client.post("/auth/login", json={
        "username": "operator", "password": "operator-wangxu-demo"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/revisions", json={
        "code": "REV-BENCH", "kiosk": "KIOSK-EAST", "version_label": "bench"}, headers=headers)
    client.post("/revisions/REV-BENCH/commands", json={
        "intent": "find-book", "locale": "zh-CN", "spoken_text": "帮我找一本书",
        "mandatory": True}, headers=headers)

    # --- uninterrupted 2000-row run ---
    items = readings(2000, "BENCH", 80)
    proc = start_worker()
    t0 = time.perf_counter()
    created = client.post("/revisions/REV-BENCH/reading-imports",
                          json={"items": items}, headers=headers).json()
    body = wait_status(client, headers, created["import_id"])
    elapsed = time.perf_counter() - t0
    proc.terminate(); proc.wait()
    checksum_full = body["import"]["result"]["checksum"]
    print(f"[full]      2000 rows in {elapsed:5.2f}s -> {2000/elapsed:6.1f} rows/s "
          f"(recorded={body['import']['result']['recorded']})")

    # --- interrupted then resumed run on a fresh revision ---
    client.post("/revisions", json={
        "code": "REV-RES", "kiosk": "KIOSK-EAST", "version_label": "resume"}, headers=headers)
    client.post("/revisions/REV-RES/commands", json={
        "intent": "find-book", "locale": "zh-CN", "spoken_text": "帮我找一本书",
        "mandatory": True}, headers=headers)
    items2 = readings(1000, "RES", 25)
    created2 = client.post("/revisions/REV-RES/reading-imports",
                           json={"items": items2}, headers=headers).json()
    proc = start_worker(failpoint=2)
    proc.wait(timeout=30)
    partial = client.get(f"/reading-imports/{created2['import_id']}", headers=headers).json()
    recorded_partial = sum(r["recorded"] for r in partial["progress"])
    proc2 = start_worker()
    body2 = wait_status(client, headers, created2["import_id"])
    proc2.terminate(); proc2.wait()
    rows = client.get("/revisions/REV-RES/voice-trials", headers=headers).json()
    print(f"[resume]    killed after {recorded_partial} committed rows; "
          f"final recorded={body2['import']['result']['recorded']}, "
          f"unique trials={len({r['ref'] for r in rows})}, "
          f"checksum={body2['import']['result']['checksum'][:16]}...")
    assert len(rows) == 1000 and len({r["ref"] for r in rows}) == 1000
    print("OK: no duplicate rows after hard kill + resume")
