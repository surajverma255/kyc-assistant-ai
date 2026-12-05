"""Demo mode, the details endpoint, rate limits and the served UI."""
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kyc_agent.api.app import WEB_DIR, create_app
from kyc_agent.api.auth import issue_token
from kyc_agent.api.ratelimit import SlidingWindowLimiter
from kyc_agent.api.settings import ApiSettings
from kyc_agent.explain import fallback_summary
from kyc_agent.schemas import DocumentType, ExtractedIdentity

SECRET = "test-secret-test-secret-test-secret-123"
APP = {"country_of_residence": "IN", "occupation_category": "salaried",
       "expected_monthly_volume_inr": 50_000, "channel": "in_branch", "declared_pep": True}


def make_client(tmp_path, monkeypatch, **overrides):
    identity = ExtractedIdentity(
        document_type=DocumentType.PASSPORT, full_name="ANITA SHARMA",
        date_of_birth=date(1991, 3, 14), id_number="Z1234567",
        issue_date=date(2020, 1, 2), expiry_date=date(2030, 1, 1), nationality="INDIAN")
    monkeypatch.setattr("kyc_agent.graph.extract_identity", lambda text: identity)
    monkeypatch.setattr("kyc_agent.graph.summarize_case",
                        lambda facts: (fallback_summary(facts), "fallback"))
    settings = ApiSettings(jwt_secret=SECRET, app_db_path=str(tmp_path / "a.db"),
                           checkpoint_db_path=str(tmp_path / "c.db"), **overrides)
    return TestClient(create_app(settings))


@pytest.fixture
def client(tmp_path, monkeypatch):
    return make_client(tmp_path, monkeypatch)


@pytest.fixture
def demo(tmp_path, monkeypatch):
    return make_client(tmp_path, monkeypatch, demo_mode=True)


def bearer(user, role):
    return {"Authorization": f"Bearer {issue_token(user, role, SECRET)}"}


def submit(c, user="intake-1"):
    r = c.post("/cases", json={"ocr_text": "x", "application": APP}, headers=bearer(user, "submitter"))
    assert r.status_code == 201, r.text
    return r.json()["case_id"]


# ---------------------------------------------------------------- demo switch

def test_demo_endpoints_do_not_exist_when_demo_mode_is_off(client):
    assert client.post("/demo/login", json={"persona": "senior"}).status_code == 404
    assert client.get("/demo/samples").status_code == 404
    assert client.get("/demo/personas").status_code == 404


def test_demo_login_gives_a_working_token_with_the_right_role(demo):
    token = demo.post("/demo/login", json={"persona": "intake"}).json()["token"]
    r = demo.post("/cases", json={"ocr_text": "x", "application": APP},
                  headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 201
    senior = demo.post("/demo/login", json={"persona": "senior"}).json()["token"]
    # a senior analyst token must not be able to submit (role separation survives demo mode)
    assert demo.post("/cases", json={"ocr_text": "x", "application": APP},
                     headers={"Authorization": f"Bearer {senior}"}).status_code == 403


def test_unknown_persona_is_rejected_and_cannot_mint_arbitrary_roles(demo):
    assert demo.post("/demo/login", json={"persona": "admin"}).status_code == 404
    assert demo.post("/demo/login", json={"persona": "intake", "role": "senior_analyst"}
                     ).json()["role"] == "submitter"


def test_samples_are_the_synthetic_golden_cases(demo):
    samples = demo.get("/demo/samples").json()
    assert len(samples) >= 20 and {"id", "ocr_text", "application"} <= set(samples[0])
    assert "expected_identity" not in samples[0]


# ---------------------------------------------------------------- details endpoint

def test_details_show_the_workflow_outcome(client):
    case_id = submit(client)
    d = client.get(f"/cases/{case_id}/details", headers=bearer("a1", "analyst")).json()
    assert d["status"] == "pending_review" and d["review_type"] == "enhanced"
    assert d["risk"]["edd_required"] is True and d["summary_source"] == "fallback"
    assert d["identity"]["full_name"] == "ANITA SHARMA"


def test_personal_data_is_limited_to_analysts(client):
    case_id = submit(client)
    assert "identity" not in client.get(f"/cases/{case_id}/details",
                                        headers=bearer("intake-1", "submitter")).json()
    assert "identity" not in client.get(f"/cases/{case_id}/details",
                                        headers=bearer("aud", "auditor")).json()


def test_details_respect_ownership_and_authentication(client):
    case_id = submit(client, user="intake-1")
    assert client.get(f"/cases/{case_id}/details").status_code == 401
    assert client.get(f"/cases/{case_id}/details",
                      headers=bearer("intake-2", "submitter")).status_code == 404


# ---------------------------------------------------------------- rate limits

def test_limiter_blocks_then_recovers_with_the_window():
    now = [0.0]
    lim = SlidingWindowLimiter(2, 10, clock=lambda: now[0])
    assert lim.allow("a") and lim.allow("a") and not lim.allow("a")
    assert lim.allow("b")                      # other visitors are unaffected
    now[0] = 11
    assert lim.allow("a")                      # window slid forward


def test_demo_per_visitor_limit_returns_429_with_retry_after(tmp_path, monkeypatch):
    c = make_client(tmp_path, monkeypatch, demo_mode=True, demo_cases_per_hour_per_ip=2)
    h = {**bearer("intake-1", "submitter"), "x-forwarded-for": "9.9.9.9"}
    body = {"ocr_text": "x", "application": APP}
    assert c.post("/cases", json=body, headers=h).status_code == 201
    assert c.post("/cases", json=body, headers=h).status_code == 201
    r = c.post("/cases", json=body, headers=h)
    assert r.status_code == 429 and "retry-after" in r.headers
    other = {**h, "x-forwarded-for": "8.8.8.8"}
    assert c.post("/cases", json=body, headers=other).status_code == 201


def test_demo_global_daily_cap_protects_the_llm_quota(tmp_path, monkeypatch):
    c = make_client(tmp_path, monkeypatch, demo_mode=True, demo_cases_per_day_total=1)
    body = {"ocr_text": "x", "application": APP}
    assert c.post("/cases", json=body, headers={**bearer("i", "submitter"), "x-forwarded-for": "1.1.1.1"}).status_code == 201
    assert c.post("/cases", json=body, headers={**bearer("i", "submitter"), "x-forwarded-for": "2.2.2.2"}).status_code == 429


def test_no_rate_limit_outside_demo_mode(client):
    for _ in range(12):
        submit(client)


# ---------------------------------------------------------------- the served UI

def test_ui_is_served_and_root_redirects_to_it(client):
    assert client.get("/ui/").status_code == 200 and "KYC Copilot" in client.get("/ui/").text
    assert client.get("/", follow_redirects=False).headers["location"] == "/ui/chat.html"
    assert client.get("/ui/app.js").status_code == 200


def test_ui_has_a_strict_csp_but_swagger_docs_are_not_broken(client):
    csp = client.get("/ui/").headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp.split("style-src")[0]
    assert "content-security-policy" not in client.get("/docs").headers


def test_ui_page_has_no_inline_script_or_external_assets():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)       # CSP-compatible
    assert not re.search(r"""(?:src|href)=["']https?://""", html.replace('href="/docs"', ""))


def test_ui_script_escapes_before_inserting_html():
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "const esc" in js
    assert "eval(" not in js and "document.write" not in js


def test_all_cases_lists_every_case_and_marks_who_handled_it(client):
    cid = submit(client, "intake-1")
    submit(client, "intake-2")
    rows = client.get("/cases", headers=bearer("a-1", "analyst")).json()
    assert len(rows) == 2 and cid in {r["case_id"] for r in rows}
    assert rows[0]["created_at"] >= rows[1]["created_at"]
    assert all(set(r) >= {"case_id", "status", "handled_by", "created_by"} for r in rows)
    assert client.get("/cases", headers=bearer("aud-1", "auditor")).status_code == 200


def test_submitter_sees_only_their_own_cases(client):
    mine = submit(client, "intake-1")
    submit(client, "intake-2")
    rows = client.get("/cases", headers=bearer("intake-1", "submitter")).json()
    assert [r["case_id"] for r in rows] == [mine]


def test_all_cases_requires_login_and_a_known_role(client):
    assert client.get("/cases").status_code in (401, 403)
    assert client.get("/cases", headers=bearer("c-1", "customer")).status_code == 403


def test_all_cases_marks_reviewer_decisions_as_human(client):
    cid = submit(client)
    r = client.post(f"/reviews/{cid}/decision", json={"decision": "approve", "notes": "ok"},
                    headers=bearer("s-1", "senior_analyst"))
    assert r.status_code == 200, r.text
    row = next(x for x in client.get("/cases", headers=bearer("s-1", "senior_analyst")).json()
               if x["case_id"] == cid)
    assert row["handled_by"] == "human" and row["status"] == "approved_by_reviewer"


def test_ui_is_always_revalidated(client):
    assert client.get("/ui/chat.js").headers["cache-control"] == "no-cache"
