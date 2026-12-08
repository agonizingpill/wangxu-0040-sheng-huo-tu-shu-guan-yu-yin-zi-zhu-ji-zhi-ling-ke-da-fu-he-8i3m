"""End-to-end daily review scenario for the 08:30 publication list.

Reproduces the brief: 48 quiet historical samples, 18 fresh onsite records,
a risk score that over-calls failures, and the review gate that forces the
predicted vs actual failure gap back within one before publication.
"""
import os
import sys

import psycopg

BACKEND = "/workspace/backend"
sys.path.insert(0, BACKEND)
os.environ.update({
    "DATABASE_URL": "postgresql://wangxu@127.0.0.1:18119/wangxu_demo",
    "REDIS_URL": "redis://127.0.0.1:16379/0",
    "JWT_SECRET": "local-demo-change-this-jwt-key-at-deployment",
    "PROJECT_ID": "wangxu-0040-demo",
    "SEED_DEMO": "false",
})

with psycopg.connect("postgresql://wangxu@127.0.0.1:18119/postgres", autocommit=True) as conn:
    conn.execute("DROP DATABASE IF EXISTS wangxu_demo WITH (FORCE)")
    conn.execute("CREATE DATABASE wangxu_demo")

from core.bootstrap import migrate  # noqa: E402
from main import app  # noqa: E402
from scripts.seed_demo import demo  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

migrate()
counts = demo()
assert counts["training_trials"]["rows"] == 48

with TestClient(app) as client:
    def login(role):
        return {"Authorization": "Bearer " + client.post("/auth/login", json={
            "username": role, "password": f"{role}-wangxu-demo"}).json()["access_token"]}

    op, admin = login("operator"), login("admin")

    client.post("/revisions", json={
        "code": "2026.12A", "kiosk": "KIOSK-EAST", "version_label": "2026-12 morning"}, headers=op)
    client.post("/revisions/2026.12A/commands", json={
        "intent": "find-book", "locale": "zh-CN", "spoken_text": "帮我找一本书",
        "mandatory": True}, headers=op)

    # 18 fresh onsite records: 5 genuinely unreadable (72 dB hall noise),
    # 13 successful, across two distinct readers.
    items = []
    for i in range(18):
        failed = i < 5
        items.append({
            "ref": f"FIELD-{i:03d}", "intent": "find-book", "locale": "zh-CN",
            "reader": ("READER-A", "READER-B")[i % 2], "provenance": "onsite",
            "words_per_min": 110 + (i % 60), "noise_db": 72 if failed else 42 + (i % 6),
            "onset_ms": 250 + (i % 250), "repeat_prompt": i % 11 == 0,
            "understood": not failed,
        })
    for item in items:
        r = client.post("/revisions/2026.12A/voice-trials", json=item, headers=op)
        assert r.status_code == 201, r.text
    for item in items:
        client.post(f"/voice-trials/{item['ref']}/assessment", headers=op)

    review = client.get("/revisions/2026.12A/review", headers=op).json()
    print("actual failures :", review["actual_failures"]["count"], review["actual_failures"]["refs"])
    print("model predicted :", review["predicted_failures"]["count"],
          review["predicted_failures"]["refs"])
    print("gap             :", review["failure_count_gap"], "| calibration gate:",
          review["calibration_gate_ok"])

    # Keyboard fallback to the same kiosk/intent.
    client.post("/revisions/2026.12A/commands/find-book/zh-CN/keyboard", json={
        "screen_path": "/reader/find", "key_trace": "Tab Tab Enter",
        "terminal_ref": "KIOSK-EAST", "reached_intent": "find-book"}, headers=op)

    review = client.get("/revisions/2026.12A/review", headers=op).json()
    print("evidence gate   :", review["evidence_gate_ok"], "| publishable:", review["publishable"])
    assert review["publishable"] is True

    signed = client.post("/revisions/2026.12A/publication", headers=admin)
    assert signed.status_code == 201, signed.text
    pub = signed.json()
    print("signed by       :", pub["signed_by"], "| checksum:", pub["checksum"][:16], "...")

    # Frozen revision: facts retained, writes refused.
    assert len(client.get("/revisions/2026.12A/voice-trials", headers=admin).json()) == 18
    again = client.post("/revisions/2026.12A/publication", headers=admin)
    print("re-sign attempt :", again.status_code, again.json()["detail"])
    print("DAILY FLOW OK")
