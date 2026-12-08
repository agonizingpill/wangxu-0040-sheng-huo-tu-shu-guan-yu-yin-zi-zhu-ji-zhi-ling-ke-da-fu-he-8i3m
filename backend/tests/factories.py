"""Helpers to build a revision with mandatory commands through the public API."""
import random

REVISION = "2026-12A"
KIOSK = "KIOSK-EAST"
LOCALE = "zh-CN"
INTENT = "find-book"


def make_revision(client, headers, revision=REVISION):
    resp = client.post("/revisions", json={
        "code": revision, "kiosk": KIOSK, "version_label": f"label-{revision}",
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    resp = client.post(f"/revisions/{revision}/commands", json={
        "intent": INTENT, "locale": LOCALE, "spoken_text": "帮我找一本书", "mandatory": True,
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    return revision


def reading(ref, reader, *, understood, noise_db, intent=INTENT, locale=LOCALE,
            words_per_min=None, onset_ms=None, repeat_prompt=False):
    rng = random.Random(ref)
    return {
        "ref": ref, "intent": intent, "locale": locale, "reader": reader,
        "provenance": "onsite",
        "words_per_min": words_per_min if words_per_min is not None else 120 + rng.randrange(0, 40),
        "noise_db": noise_db,
        "onset_ms": onset_ms if onset_ms is not None else 300 + rng.randrange(0, 200),
        "repeat_prompt": repeat_prompt,
        "understood": understood,
    }


def readings(count, prefix, *, fail_count, readers=("READER-A", "READER-B")):
    """Deterministic set: the first fail_count refs fail at hall-level noise."""
    items = []
    for i in range(count):
        failed = i < fail_count
        reader = readers[i % len(readers)]
        items.append(reading(
            f"{prefix}-{i:04d}", reader,
            understood=not failed,
            noise_db=72 if failed else 42 + (i % 6),
            words_per_min=110 + (i % 60),
            onset_ms=250 + (i % 250),
            repeat_prompt=(i % 11 == 0),
        ))
    return items


def wait_job(client, headers, job_id, timeout=60):
    from tests.conftest import wait_for

    def check():
        row = client.get(f"/jobs/{job_id}", headers=headers).json()
        return row if row["status"] in ("succeeded", "failed") else None

    return wait_for(check, timeout=timeout)


def wait_import(client, headers, import_id, timeout=60):
    from tests.conftest import wait_for

    def check():
        body = client.get(f"/reading-imports/{import_id}", headers=headers).json()
        return body if body["import"]["status"] == "completed" else None

    return wait_for(check, timeout=timeout)
