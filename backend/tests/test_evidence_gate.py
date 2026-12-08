"""Role boundaries and the mandatory-evidence publication gate."""
from tests import factories


def test_viewer_cannot_record_and_operator_cannot_sign(client, auth):
    viewer = auth.for_role("viewer")
    operator = auth.for_role("operator")

    resp = client.post("/revisions", json={
        "code": "REV-AUTH", "kiosk": factories.KIOSK, "version_label": "v-auth",
    }, headers=viewer)
    assert resp.status_code == 403

    revision = factories.make_revision(client, operator, revision="REV-AUTH")

    # No evidence yet: review reports gaps and publication is refused.
    review = client.get(f"/revisions/{revision}/review", headers=viewer).json()
    assert review["evidence_gate_ok"] is False
    assert review["publishable"] is False
    gaps = review["commands"][0]["gaps"]
    assert any("two distinct successful onsite reader" in g for g in gaps)
    assert any("keyboard alternative" in g for g in gaps)

    resp = client.post(f"/revisions/{revision}/publication", headers=operator)
    assert resp.status_code == 403  # only admin signs


def test_two_distinct_readers_and_keyboard_path_are_required(client, auth, worker):
    operator = auth.for_role("operator")
    admin = auth.for_role("admin")
    revision = factories.make_revision(client, operator, revision="REV-EVID")
    reader_a = factories.reading("EVID-A1", "READER-A", understood=True, noise_db=45)
    reader_b = factories.reading("EVID-B1", "READER-B", understood=True, noise_db=41)

    for item in (reader_a, reader_b):
        resp = client.post(f"/revisions/{revision}/voice-trials", json=item, headers=operator)
        assert resp.status_code == 201, resp.text
        resp = client.post(f"/voice-trials/{item['ref']}/assessment", headers=operator)
        assert resp.status_code == 201, resp.text

    # One reader twice does not satisfy the two-distinct-reader rule.
    duplicate = factories.reading("EVID-A2", "READER-A", understood=True, noise_db=40)
    client.post(f"/revisions/{revision}/voice-trials", json=duplicate, headers=operator)
    client.post("/voice-trials/EVID-A2/assessment", headers=operator)
    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    readers = review["commands"][0]["distinct_successful_readers"]
    assert sorted(readers) == ["READER-A", "READER-B"]
    assert len(readers) == len(set(readers))

    # Keyboard path must land on the same kiosk and same intent.
    bad = client.post(
        f"/revisions/{revision}/commands/{factories.INTENT}/{factories.LOCALE}/keyboard",
        json={"screen_path": "/reader/other", "key_trace": "Tab Tab Enter",
              "terminal_ref": "KIOSK-WEST", "reached_intent": factories.INTENT},
        headers=operator,
    )
    assert bad.status_code == 409
    good = client.post(
        f"/revisions/{revision}/commands/{factories.INTENT}/{factories.LOCALE}/keyboard",
        json={"screen_path": "/reader/find", "key_trace": "Tab Tab Enter",
              "terminal_ref": factories.KIOSK, "reached_intent": factories.INTENT},
        headers=operator,
    )
    assert good.status_code == 200, good.text

    review = client.get(f"/revisions/{revision}/review", headers=operator).json()
    assert review["evidence_gate_ok"] is True
    assert review["commands"][0]["keyboard"]["key_trace"] == "Tab Tab Enter"

    # Only an independent admin can sign; operators cannot reach the route.
    own = client.post(f"/revisions/{revision}/publication", headers=operator)
    assert own.status_code == 403
    signed = client.post(f"/revisions/{revision}/publication", headers=admin)
    assert signed.status_code == 201, signed.text
    pub = client.get(f"/revisions/{revision}/publication", headers=admin).json()
    assert len(pub["checksum"]) == 64
    assert pub["signed_by"] == "admin"
    assert revision != pub["signed_by"]

    # Frozen revision rejects further writes, but records are retained.
    frozen = client.post(
        f"/revisions/{revision}/commands/{factories.INTENT}/{factories.LOCALE}/keyboard",
        json={"screen_path": "/reader/find", "key_trace": "Tab Enter",
              "terminal_ref": factories.KIOSK, "reached_intent": factories.INTENT},
        headers=operator,
    )
    assert frozen.status_code == 409
    trials = client.get(f"/revisions/{revision}/voice-trials", headers=admin).json()
    assert {t["ref"] for t in trials} >= {"EVID-A1", "EVID-B1", "EVID-A2"}


def test_preparer_cannot_sign_their_own_revision(client, auth):
    operator = auth.for_role("operator")
    admin = auth.for_role("admin")
    revision = factories.make_revision(client, admin, revision="REV-SELF")
    # admin prepared this revision and is the only signer role: self-sign is 409.
    resp = client.post(f"/revisions/{revision}/publication", headers=admin)
    assert resp.status_code == 409
    assert "independent" in resp.json()["detail"]
    assert client.get(f"/revisions/{revision}/publication", headers=operator).status_code == 404
