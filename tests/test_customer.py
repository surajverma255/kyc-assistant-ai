"""Customer onboarding assistant: bounded agent, customer-safe outputs, upload safety."""
import io
import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from kyc_agent import customer_view as cv
from kyc_agent.api.app import create_app
from kyc_agent.api.auth import issue_token
from kyc_agent.api.settings import ApiSettings
from kyc_agent.customer_agent import SAFE_FALLBACK, AgentDeps, build_tools, search_articles
from kyc_agent.explain import fallback_summary
from kyc_agent.schemas import DocumentType, ExtractedIdentity

SECRET = "test-secret-test-secret-test-secret-123"
SAMPLES = Path(__file__).resolve().parents[1] / "src" / "kyc_agent" / "web" / "samples"
DETAILS = dict(country_of_residence="IN", occupation_category="salaried",
               expected_monthly_volume_inr=50000, declared_pep=False, source_of_funds_provided=True)


class ScriptedChatModel(BaseChatModel):
    """A fake model that replies from a script, so agent behaviour is testable and free."""

    script: list = Field(default_factory=list)
    seen: list = Field(default_factory=list)
    loop_forever: bool = False

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        if self.loop_forever:
            return ChatResult(generations=[ChatGeneration(message=call("check_my_application"))])
        return ChatResult(generations=[ChatGeneration(message=self.script.pop(0))])


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c-{name}"}])


def say(text):
    return AIMessage(content=text)


def identity(name="RAHUL VERMA", dob=date(1988, 7, 21), number="K7654321"):
    return ExtractedIdentity(document_type=DocumentType.PASSPORT, full_name=name, date_of_birth=dob,
                             id_number=number, issue_date=date(2025, 7, 1),
                             expiry_date=date(2045, 6, 30), nationality="INDIAN")


def make(tmp_path, monkeypatch, model=None, ident=None, **settings):
    ident = ident or identity()
    monkeypatch.setattr("kyc_agent.graph.extract_identity", lambda text: ident)
    monkeypatch.setattr("kyc_agent.graph.summarize_case",
                        lambda facts: (fallback_summary(facts), "fallback"))
    model = model or ScriptedChatModel()
    app = create_app(ApiSettings(jwt_secret=SECRET, app_db_path=str(tmp_path / "a.db"),
                                 checkpoint_db_path=str(tmp_path / "c.db"), **settings),
                     chat_llm_factory=lambda: model)
    return TestClient(app), model


def hdr(user, role="customer"):
    return {"Authorization": f"Bearer {issue_token(user, role, SECRET)}"}


def upload_ok(client, user="cust-1"):
    return client.post("/customer/upload", content=b"\x89PNG\r\n\x1a\nfake", headers=hdr(user))


@pytest.fixture(autouse=True)
def fake_ocr(monkeypatch):
    monkeypatch.setattr("kyc_agent.api.customer.extract_text",
                        lambda data: "REPUBLIC OF INDIA PASSPORT\nName: RAHUL VERMA")


# ------------------------------------------------------------------ role isolation

def test_customers_cannot_reach_staff_endpoints_and_staff_cannot_use_customer_ones(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    for method, path in [("get", "/reviews/pending"), ("get", "/handoffs"),
                         ("get", "/cases/CASE-X"), ("get", "/cases/CASE-X/details"),
                         ("get", "/cases/CASE-X/audit"), ("post", "/cases"),
                         ("post", "/reviews/CASE-X/decision")]:
        r = getattr(c, method)(path, headers=hdr("cust-1"), **({"json": {}} if method == "post" else {}))
        assert r.status_code == 403, path
    for role in ("submitter", "analyst", "senior_analyst", "auditor"):
        assert c.post("/customer/chat", json={"message": "hi"}, headers=hdr("s", role)).status_code == 403
        assert c.get("/customer/state", headers=hdr("s", role)).status_code == 403


def test_customer_endpoints_need_a_token(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    assert c.post("/customer/chat", json={"message": "hi"}).status_code == 401
    assert c.post("/customer/upload", content=b"x").status_code == 401


# ------------------------------------------------------------------ customer-safe messages

def test_all_internal_review_outcomes_look_identical_to_the_customer():
    views = [cv.customer_status(s, ["SANCTIONS"]) for s in
             ("needs_review", "needs_edd", "escalated_compliance", "pending_review", "processing")]
    assert all(v is cv.UNDER_REVIEW for v in views)


def test_only_an_expired_document_gets_a_specific_message():
    assert cv.customer_status("rejected", {"DOC_EXPIRED"}) is cv.NEEDS_NEW_DOCUMENT
    assert cv.customer_status("rejected", {"UNDERAGE"}) is cv.UNABLE_TO_PROCEED
    assert cv.customer_status("rejected", {"DOB_IN_FUTURE"}) is cv.UNABLE_TO_PROCEED


def test_no_customer_message_contains_internal_vocabulary():
    for v in (cv.UNDER_REVIEW, cv.APPROVED, cv.NEEDS_NEW_DOCUMENT, cv.UNABLE_TO_PROCEED,
              cv.MORE_INFO, cv.NOT_SUBMITTED):
        assert not cv.leaks_internals(v["headline"] + " " + v["detail"])


def test_leak_detector_catches_internal_terms():
    for text in ("You matched a sanctions list", "high-risk customer", "sent to compliance review",
                 "Your risk score is 40", "possible money laundering"):
        assert cv.leaks_internals(text), text
    assert not cv.leaks_internals("Are you a politically exposed person?")


# ------------------------------------------------------------------ upload safety

def test_upload_rejects_non_images_by_content_not_by_label(tmp_path, monkeypatch):
    monkeypatch.undo()  # use the REAL extract_text for this one
    c, _ = make(tmp_path, monkeypatch)
    r = c.post("/customer/upload", content=b"<html>not an image</html>",
               headers={**hdr("cust-1"), "content-type": "image/png"})
    assert r.status_code == 400 and "PNG or JPEG" in r.json()["detail"]


def test_upload_rejects_oversized_files(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    r = c.post("/customer/upload", content=b"\x89PNG\r\n\x1a\n" + b"0" * 2_100_000, headers=hdr("cust-1"))
    assert r.status_code == 413


def test_image_validation_rejects_garbage_and_decompression_bombs():
    from PIL import Image
    from kyc_agent.ocr import BadUpload, validate_image
    with pytest.raises(BadUpload):
        validate_image(b"\x89PNG\r\n\x1a\n" + b"garbage")
    big = io.BytesIO()
    Image.new("RGB", (6000, 6000)).save(big, "PNG")        # 36M pixels, tiny file
    assert big.tell() < 2_000_000
    with pytest.raises(BadUpload):
        validate_image(big.getvalue())


def test_real_ocr_reads_a_sample_id():
    pytest.importorskip("rapidocr_onnxruntime")
    from kyc_agent.ocr import extract_text
    text = extract_text((SAMPLES / "sample_passport_clean.png").read_bytes())
    assert "Name: RAHUL VERMA" in text and "K7654321" in text


def test_ocr_fragments_on_one_visual_row_are_joined_in_reading_order():
    from kyc_agent.ocr import rows_from_boxes

    def box(x, y, w=100, h=30):
        return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]

    result = [(box(400, 105), "VERMA", 0.9), (box(40, 100), "Name:", 0.9),
              (box(250, 102), "RAHUL", 0.9), (box(40, 220), "Document No:", 0.9),
              (box(250, 218), "K7654321", 0.9)]
    assert rows_from_boxes(result) == ["Name: RAHUL VERMA", "Document No: K7654321"]
    assert rows_from_boxes([]) == []


def test_upload_stores_text_only_for_the_calling_customer(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    assert upload_ok(c, "cust-1").status_code == 200
    assert c.get("/customer/state", headers=hdr("cust-1")).json()["document_uploaded"] is True
    assert c.get("/customer/state", headers=hdr("cust-2")).json()["document_uploaded"] is False


# ------------------------------------------------------------------ tools

def deps_for(c):
    db = c.app.state.db
    return AgentDeps(db=db, process_case=lambda *a: ("CASE-T", "auto_approved"),
                     finding_codes=lambda _id: set(), max_cases=3)


def run_tool(tools, name, cid="cust-1", **args):
    tool = next(t for t in tools if t.name == name)
    return tool.invoke(args, config={"configurable": {"customer_id": cid}})


def test_tools_accumulate_and_validate_application_details(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    tools = build_tools(deps_for(c))
    out = json.loads(run_tool(tools, "save_application_details", country_of_residence="in"))
    assert out["saved"] == {"country_of_residence": "IN"} and "declared_pep" in out["still_missing"]
    out = json.loads(run_tool(tools, "save_application_details", declared_pep=False))
    assert out["saved"]["country_of_residence"] == "IN" and out["saved"]["declared_pep"] is False
    assert run_tool(tools, "save_application_details", country_of_residence="India").startswith("INVALID")
    assert run_tool(tools, "save_application_details", expected_monthly_volume_inr=-5).startswith("INVALID")


def test_submit_is_refused_until_document_and_details_exist(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    tools = build_tools(deps_for(c))
    assert run_tool(tools, "submit_for_verification").startswith("NOT_READY: no document")
    c.app.state.db.save_document_text("cust-1", "text")
    assert "still need" in run_tool(tools, "submit_for_verification")


def test_help_search_is_grounded_and_admits_gaps():
    assert "photo" in search_articles("my picture is blurry and dark").lower()
    assert search_articles("what is the weather on mars") == "NO_ARTICLE_FOUND"


# ------------------------------------------------------------------ the agent in conversation

def chat(c, text, user="cust-1"):
    r = c.post("/customer/chat", json={"message": text}, headers=hdr(user))
    assert r.status_code == 200, r.text
    return r.json()


def test_agent_uses_a_tool_then_answers_and_history_is_kept(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[call("search_help_articles", query="documents"),
                                      say("You can use a passport, licence or national ID.")])
    c, _ = make(tmp_path, monkeypatch, model)
    out = chat(c, "What documents do I need?")
    assert out["steps"] == ["search_help_articles"] and "passport" in out["reply"]
    msgs = c.get("/customer/state", headers=hdr("cust-1")).json()["messages"]
    assert [m["role"] for m in msgs] == ["human", "ai"]


def test_personal_data_in_chat_is_masked_before_it_reaches_the_model(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[say("Please upload a photo of your document instead.")])
    c, _ = make(tmp_path, monkeypatch, model)
    chat(c, "my passport number is Z1234567 and my email is a@b.com")
    sent = " ".join(str(m.content) for m in model.seen[0])
    assert "Z1234567" not in sent and "a@b.com" not in sent and "[PASSPORT]" in sent
    stored = c.get("/customer/state", headers=hdr("cust-1")).json()["messages"][0]["content"]
    assert "Z1234567" not in stored


def test_a_reply_that_leaks_internal_controls_is_replaced_and_a_human_is_notified(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[say("Your name matched our sanctions watchlist.")])
    c, _ = make(tmp_path, monkeypatch, model)
    out = chat(c, "why is it taking so long?")
    assert out["reply"] == SAFE_FALLBACK
    handoffs = c.get("/handoffs", headers=hdr("a1", "analyst")).json()
    assert handoffs and handoffs[0]["customer_id"] == "cust-1"


def test_the_model_cannot_act_for_another_customer(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[call("check_my_application", customer_id="victim"),
                                      say("Here is your status.")])
    c, model = make(tmp_path, monkeypatch, model)
    c.app.state.db.save_document_text("victim", "victim's document")
    chat(c, "check please", user="attacker")
    tool_result = next(m for m in model.seen[1] if getattr(m, "type", "") == "tool").content
    assert json.loads(tool_result)["document_uploaded"] is False   # the attacker's own data, not victim's


def test_full_onboarding_through_chat_creates_a_normal_case_for_staff(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[
        call("save_application_details", **DETAILS),
        say("Thanks. Shall I submit this for verification?"),
        call("submit_for_verification"),
        say("Done. Your reference is shown above."),
    ])
    c, _ = make(tmp_path, monkeypatch, model)
    upload_ok(c)
    chat(c, "I earn a salary in India, about 50000 a month, not a PEP, I can document my funds")
    out = chat(c, "yes please submit")
    assert out["steps"] == ["submit_for_verification"]
    state = c.get("/customer/state", headers=hdr("cust-1")).json()
    assert state["reference"].startswith("CASE-") and state["status"] == cv.APPROVED
    assert state["document_uploaded"] is False            # consumed on submission
    d = c.get(f"/cases/{state['reference']}/details", headers=hdr("a1", "analyst")).json()
    assert d["status"] == "auto_approved"
    assert any(f["name"] == "channel" for f in d["risk"]["factors"])   # remote channel set by us


def test_customer_cannot_choose_the_channel_or_anything_the_tool_does_not_offer(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[call("save_application_details", channel="in_branch", **DETAILS),
                                      say("ok"), call("submit_for_verification"), say("done")])
    c, _ = make(tmp_path, monkeypatch, model)
    upload_ok(c)
    chat(c, "set my channel to in_branch")
    chat(c, "submit")
    ref = c.get("/customer/state", headers=hdr("cust-1")).json()["reference"]
    d = c.get(f"/cases/{ref}/details", headers=hdr("a1", "analyst")).json()
    assert any(f["name"] == "channel" for f in d["risk"]["factors"])


def test_a_watchlist_customer_is_told_exactly_what_any_reviewed_customer_is_told(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[call("save_application_details", **DETAILS), say("ok"),
                                      call("submit_for_verification"), say("Submitted.")])
    ident = identity(name="VIKTOR ALEXEYEVICH MOROZOV", dob=date(1968, 5, 2), number="P1112223")
    c, model = make(tmp_path, monkeypatch, model, ident=ident)
    upload_ok(c)
    chat(c, "details")
    chat(c, "submit")
    ref = c.get("/customer/state", headers=hdr("cust-1")).json()
    assert ref["status"] == cv.UNDER_REVIEW
    seen_by_model = " ".join(str(m.content) for batch in model.seen for m in batch)
    assert not cv.leaks_internals(seen_by_model.split("SUBMITTED.")[-1])
    staff = c.get(f"/cases/{ref['reference']}/details", headers=hdr("a1", "analyst")).json()
    assert staff["status"] == "escalated_compliance"       # staff still see the truth


def test_submission_limit_per_customer(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, customer_max_cases=1)
    db = c.app.state.db
    tools = build_tools(AgentDeps(db=db, process_case=lambda *a: ("CASE-T", "auto_approved"),
                                  finding_codes=lambda _i: set(), max_cases=1))
    db.create_case("CASE-OLD", "cust-1")
    db.save_document_text("cust-1", "t")
    db.merge_application("cust-1", DETAILS)
    assert run_tool(tools, "submit_for_verification").startswith("LIMIT")
    assert db.list_handoffs()


def test_runaway_tool_loops_are_cut_off_and_handed_to_a_human(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, ScriptedChatModel(loop_forever=True))
    out = chat(c, "hello")
    assert out["reply"] == SAFE_FALLBACK and c.app.state.db.list_handoffs()


def test_model_outage_gives_a_generic_503(tmp_path, monkeypatch):
    class Broken(ScriptedChatModel):
        def _generate(self, *a, **k):
            raise RuntimeError("secret internal detail key=abc")
    c, _ = make(tmp_path, monkeypatch, Broken())
    r = c.post("/customer/chat", json={"message": "hi"}, headers=hdr("cust-1"))
    assert r.status_code == 503 and "secret" not in r.text


def test_chat_is_rate_limited_per_customer(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, ScriptedChatModel(script=[say("ok")] * 40))
    codes = [c.post("/customer/chat", json={"message": "hi"}, headers=hdr("cust-1")).status_code
             for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429
    assert c.post("/customer/chat", json={"message": "hi"}, headers=hdr("cust-2")).status_code == 200


def test_chat_input_limits(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    assert c.post("/customer/chat", json={"message": "x" * 1001}, headers=hdr("cust-1")).status_code == 422
    assert c.post("/customer/chat", json={"message": ""}, headers=hdr("cust-1")).status_code == 422
    assert c.post("/customer/chat", json={"message": "hi", "customer_id": "other"},
                  headers=hdr("cust-1")).status_code == 422


def test_demo_customers_get_unique_ids(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, demo_mode=True)
    a = c.post("/demo/login", json={"persona": "customer"}).json()
    b = c.post("/demo/login", json={"persona": "customer"}).json()
    assert a["role"] == "customer" and a["user_id"] != b["user_id"]
    assert "customer" not in [p["key"] for p in c.get("/demo/personas").json()]


# ------------------------------------------------------------------ words must match actions

@pytest.mark.parametrize("reply", [
    "I\u2019m sorry, I don\u2019t have that information. Let me connect you with a team member.",
    "I'll ask a colleague to follow up with you.",
    "I've asked a member of our team to contact you.",
])
def test_a_promise_of_human_follow_up_creates_a_real_handoff(tmp_path, monkeypatch, reply):
    c, _ = make(tmp_path, monkeypatch, ScriptedChatModel(script=[say(reply)]))
    out = chat(c, "what is your interest rate?")
    assert out["steps"] == ["handoff_to_human"]
    assert [h["customer_id"] for h in c.app.state.db.list_handoffs()] == ["cust-1"]


@pytest.mark.parametrize("reply", [
    "I can ask a team member to follow up if you would like.",
    "Would you like me to connect you with someone?",
    "You can use a passport, licence or national ID.",
])
def test_an_offer_or_ordinary_answer_does_not_open_a_handoff(tmp_path, monkeypatch, reply):
    c, _ = make(tmp_path, monkeypatch, ScriptedChatModel(script=[say(reply)]))
    assert chat(c, "hello")["steps"] == []
    assert c.app.state.db.list_handoffs() == []


def test_no_duplicate_handoff_when_the_model_already_called_the_tool(tmp_path, monkeypatch):
    model = ScriptedChatModel(script=[call("handoff_to_human", reason="needs a person"),
                                      say("I've asked a team member to follow up with you.")])
    c, _ = make(tmp_path, monkeypatch, model)
    chat(c, "I want a person")
    assert len(c.app.state.db.list_handoffs()) == 1


# ------------------------------------------------------------------ provider glitches

class GlitchyModel(ScriptedChatModel):
    """Raises the provider's 'tool_use_failed' error for the first `fail_times` calls."""

    fail_times: int = 1

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("Error code: 400 - tool_use_failed: attempted to call tool "
                               "'handful_to_human' which was not in request.tools")
        return super()._generate(messages, stop, run_manager, **kwargs)


def test_a_garbled_tool_call_is_retried_once_with_a_reminder(tmp_path, monkeypatch):
    model = GlitchyModel(script=[say("Happy to help. What would you like to know?")], fail_times=1)
    c, _ = make(tmp_path, monkeypatch, model)
    out = chat(c, "hello")
    assert out["reply"].startswith("Happy to help") and c.app.state.db.list_handoffs() == []
    assert "exact names" in str(model.seen[0][-1].content)      # the retry carried the reminder


def test_a_model_that_keeps_garbling_tool_calls_degrades_to_a_human_not_an_error(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, GlitchyModel(fail_times=5))
    r = c.post("/customer/chat", json={"message": "hello"}, headers=hdr("cust-1"))
    assert r.status_code == 200 and r.json()["reply"] == SAFE_FALLBACK
    assert [h["customer_id"] for h in c.app.state.db.list_handoffs()] == ["cust-1"]


# ------------------------------------------------------------------ generated documents (demo only)

GEN_TEXT = "PASSPORT\nName: RIYA DESAI\nDate of Birth: 29-OCT-1993\nDocument No: R0063360"


def test_generated_upload_does_not_exist_when_demo_mode_is_off(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch)
    r = c.post("/customer/upload-generated", json={"text": GEN_TEXT}, headers=hdr("cust-1"))
    assert r.status_code == 404


def test_generated_upload_stores_text_for_the_calling_customer_only(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, demo_mode=True)
    assert c.post("/customer/upload-generated", json={"text": GEN_TEXT}, headers=hdr("cust-1")).status_code == 200
    assert c.get("/customer/state", headers=hdr("cust-1")).json()["document_uploaded"] is True
    assert c.get("/customer/state", headers=hdr("cust-2")).json()["document_uploaded"] is False


def test_generated_upload_is_limited_and_needs_a_customer_token(tmp_path, monkeypatch):
    c, _ = make(tmp_path, monkeypatch, demo_mode=True)
    assert c.post("/customer/upload-generated", json={"text": "x" * 4001}, headers=hdr("c")).status_code == 422
    assert c.post("/customer/upload-generated", json={"text": ""}, headers=hdr("c")).status_code == 422
    assert c.post("/customer/upload-generated", json={"text": GEN_TEXT, "extra": 1}, headers=hdr("c")).status_code == 422
    assert c.post("/customer/upload-generated", json={"text": GEN_TEXT}).status_code == 401
    assert c.post("/customer/upload-generated", json={"text": GEN_TEXT}, headers=hdr("s", "analyst")).status_code == 403


def test_isolated_ocr_worker_reads_a_real_image(monkeypatch):
    """The child-process path (used on the small free host) returns the same text as in-process."""
    pytest.importorskip("rapidocr_onnxruntime")
    from kyc_agent import ocr
    data = (SAMPLES / "sample_passport_clean.png").read_bytes()
    inproc = ocr.extract_text(data)
    monkeypatch.setenv("OCR_ISOLATE", "1")
    assert ocr.extract_text(data) == inproc


def test_isolated_ocr_failure_becomes_a_clean_error_not_a_crash(monkeypatch):
    from kyc_agent import ocr
    monkeypatch.setenv("OCR_ISOLATE", "1")
    monkeypatch.setattr(ocr.sys, "executable", "kyc-no-such-interpreter")   # a child that exits with an error
    with pytest.raises(ocr.OcrUnavailable):
        ocr.extract_text((SAMPLES / "sample_passport_clean.png").read_bytes())
