"""API tests. The real FastAPI app and the real LangGraph workflow run; only the two
LLM-backed steps (extraction and summary) are replaced with deterministic stand-ins."""
import sqlite3
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from kyc_agent.api.app import create_app
from kyc_agent.api.auth import issue_token
from kyc_agent.api.settings import ApiSettings
from kyc_agent.explain import fallback_summary
from kyc_agent.schemas import DocumentType, ExtractedIdentity

SECRET = "test-secret-test-secret-test-secret-123"

LOW_APP = {"country_of_residence": "IN", "occupation_category": "salaried",
           "expected_monthly_volume_inr": 50_000, "channel": "in_branch"}
MEDIUM_APP = {**LOW_APP, "channel": "digital_remote", "expected_monthly_volume_inr": 1_500_000}
PEP_APP = {**LOW_APP, "declared_pep": True}


def auth(user: str, role: str, secret: str = SECRET, **kw) -> dict:
    return {"Authorization": f"Bearer {issue_token(user, role, secret, **kw)}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    identity = ExtractedIdentity(
        document_type=DocumentType.PASSPORT, full_name="ANITA SHARMA",
        date_of_birth=date(1991, 3, 14), id_number="Z1234567",
        issue_date=date(2020, 1, 2), expiry_date=date(2030, 1, 1), nationality="INDIAN")
    monkeypatch.setattr("kyc_agent.graph.extract_identity", lambda text: identity)
    monkeypatch.setattr("kyc_agent.graph.summarize_case",
                        lambda facts: (fallback_summary(facts), "fallback"))
    settings = ApiSettings(jwt_secret=SECRET,
                           app_db_path=str(tmp_path / "app.db"),
                           checkpoint_db_path=str(tmp_path / "checkpoints.db"))
    return TestClient(create_app(settings))


def submit(client, application, user="intake-1"):
    return client.post("/cases", json={"ocr_text": "doc text", "application": application},
                       headers=auth(user, "submitter"))


# ---------- authentication ----------

def test_missing_token_is_401(client):
    assert client.get("/reviews/pending").status_code == 401


def test_garbage_token_is_401(client):
    r = client.get("/reviews/pending", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_expired_token_is_401(client):
    assert client.get("/reviews/pending", headers=auth("a1", "analyst", minutes=-1)).status_code == 401


def test_token_signed_with_another_secret_is_401(client):
    forged = auth("a1", "senior_analyst", secret="another-secret-another-secret-12345")
    assert client.get("/reviews/pending", headers=forged).status_code == 401


def test_token_with_unknown_role_is_401(client):
    assert client.get("/reviews/pending", headers=auth("a1", "superuser")).status_code == 401


# ---------- authorisation ----------

def test_submitter_cannot_list_review_queue(client):
    assert client.get("/reviews/pending", headers=auth("intake-1", "submitter")).status_code == 403


def test_analyst_cannot_submit_cases(client):
    r = client.post("/cases", json={"ocr_text": "x", "application": LOW_APP},
                    headers=auth("a1", "analyst"))
    assert r.status_code == 403


def test_submitter_cannot_see_another_submitters_case(client):
    case_id = submit(client, LOW_APP, user="intake-1").json()["case_id"]
    assert client.get(f"/cases/{case_id}", headers=auth("intake-2", "submitter")).status_code == 404
    assert client.get(f"/cases/{case_id}", headers=auth("intake-1", "submitter")).status_code == 200


def test_audit_trail_is_for_auditors_and_seniors_only(client):
    case_id = submit(client, LOW_APP).json()["case_id"]
    path = f"/cases/{case_id}/audit"
    assert client.get(path, headers=auth("x", "auditor")).status_code == 200
    assert client.get(path, headers=auth("x", "senior_analyst")).status_code == 200
    assert client.get(path, headers=auth("x", "analyst")).status_code == 403


# ---------- workflow through the API ----------

def test_low_risk_case_auto_approves_and_skips_the_queue(client):
    r = submit(client, LOW_APP)
    assert r.status_code == 201 and r.json()["status"] == "auto_approved"
    assert client.get("/reviews/pending", headers=auth("a1", "analyst")).json() == []


def test_enhanced_case_enters_the_queue(client):
    case_id = submit(client, PEP_APP).json()["case_id"]
    queue = client.get("/reviews/pending", headers=auth("a1", "analyst")).json()
    assert [(q["case_id"], q["review_type"]) for q in queue] == [(case_id, "enhanced")]


def test_analyst_cannot_approve_enhanced_and_the_attempt_is_audited(client):
    case_id = submit(client, PEP_APP).json()["case_id"]
    r = client.post(f"/reviews/{case_id}/decision", json={"decision": "approve"},
                    headers=auth("analyst-7", "analyst"))
    assert r.status_code == 422 and "senior analyst" in r.json()["detail"]

    assert client.get(f"/cases/{case_id}", headers=auth("a", "analyst")).json()["status"] == "pending_review"
    events = client.get(f"/cases/{case_id}/audit", headers=auth("aud", "auditor")).json()
    refused = [e for e in events if e["event_type"] == "decision_refused"]
    assert len(refused) == 1 and refused[0]["actor_id"] == "analyst-7"


def test_senior_approval_completes_the_case_with_a_full_audit_trail(client):
    case_id = submit(client, PEP_APP).json()["case_id"]
    client.post(f"/reviews/{case_id}/decision", json={"decision": "approve"},
                headers=auth("analyst-7", "analyst"))
    r = client.post(f"/reviews/{case_id}/decision", json={"decision": "approve"},
                    headers=auth("senior-2", "senior_analyst"))
    assert r.status_code == 200 and r.json()["status"] == "approved_by_reviewer"

    events = client.get(f"/cases/{case_id}/audit", headers=auth("aud", "auditor")).json()
    assert [e["event_type"] for e in events] == [
        "case_submitted", "case_paused_for_review", "decision_refused", "decision_accepted"]
    assert events[-1]["actor_id"] == "senior-2" and events[-1]["actor_role"] == "senior_analyst"
    for e in events:  # every event carries a timezone-aware UTC timestamp
        assert datetime.fromisoformat(e["ts_utc"]).utcoffset().total_seconds() == 0


def test_a_decided_case_cannot_be_decided_again(client):
    case_id = submit(client, MEDIUM_APP).json()["case_id"]
    ok = client.post(f"/reviews/{case_id}/decision", json={"decision": "approve"},
                     headers=auth("analyst-7", "analyst"))
    assert ok.status_code == 200
    again = client.post(f"/reviews/{case_id}/decision", json={"decision": "reject", "notes": "x"},
                        headers=auth("analyst-8", "analyst"))
    assert again.status_code == 409


def test_missing_notes_gives_a_readable_422(client):
    case_id = submit(client, MEDIUM_APP).json()["case_id"]
    r = client.post(f"/reviews/{case_id}/decision", json={"decision": "reject"},
                    headers=auth("analyst-7", "analyst"))
    assert r.status_code == 422 and "notes are required" in r.json()["detail"]


def test_claiming_a_senior_role_in_the_body_grants_nothing(client):
    """Security property: identity comes from the token, whatever the body says."""
    case_id = submit(client, PEP_APP).json()["case_id"]
    r = client.post(f"/reviews/{case_id}/decision",
                    json={"decision": "approve", "reviewer_role": "senior_analyst",
                          "reviewer_id": "senior-2"},
                    headers=auth("analyst-7", "analyst"))
    assert r.status_code == 422
    assert client.get(f"/cases/{case_id}", headers=auth("a", "analyst")).json()["status"] == "pending_review"


def test_unknown_fields_in_the_decision_body_are_rejected(client):
    """API hygiene: on a case an analyst MAY approve, an extra identity field must still
    be refused outright, not silently ignored (so a mistake or probe is visible)."""
    case_id = submit(client, MEDIUM_APP).json()["case_id"]
    r = client.post(f"/reviews/{case_id}/decision",
                    json={"decision": "approve", "reviewer_role": "senior_analyst"},
                    headers=auth("analyst-7", "analyst"))
    assert r.status_code == 422
    assert client.get(f"/cases/{case_id}", headers=auth("a", "analyst")).json()["status"] == "pending_review"


def test_unknown_case_is_404(client):
    r = client.post("/reviews/CASE-NOPE/decision", json={"decision": "approve"},
                    headers=auth("a1", "analyst"))
    assert r.status_code == 404


# ---------- the database itself ----------

def test_audit_log_is_append_only(client):
    case_id = submit(client, LOW_APP).json()["case_id"]
    conn = client.app.state.db.conn
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE audit_events SET actor_id='mallory' WHERE case_id=?", (case_id,))
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM audit_events WHERE case_id=?", (case_id,))


def test_only_one_reviewer_can_claim_a_case(client):
    case_id = submit(client, MEDIUM_APP).json()["case_id"]
    db = client.app.state.db
    assert db.claim_for_decision(case_id) is True
    assert db.claim_for_decision(case_id) is False
    db.release_claim(case_id)
    assert db.claim_for_decision(case_id) is True
