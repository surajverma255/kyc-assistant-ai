import json
import logging
import uuid
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import to_jsonable_python

from kyc_agent.api.auth import Principal, require_roles
from kyc_agent.api.db import AppDB
from kyc_agent.api.demo import register_demo
from kyc_agent.api.customer import register_customer
from kyc_agent.api.ratelimit import SlidingWindowLimiter, client_ip
from kyc_agent.api.settings import ApiSettings
from kyc_agent.checkpointing import make_checkpointer
from kyc_agent.graph import build_graph
from kyc_agent.review import DecisionRefused, validate_decision
from kyc_agent.risk import ApplicationData

logger = logging.getLogger(__name__)

SYSTEM = ("system", "system")
WEB_DIR = Path(__file__).resolve().parents[1] / "web"

# The UI is served from our own origin and loads nothing from elsewhere. If an XSS bug
# ever slipped in, this policy still stops injected script from running or phoning home.
SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; "
                                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                                "base-uri 'none'; form-action 'self'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class NewCase(BaseModel):
    ocr_text: str = Field(min_length=1, max_length=20_000)
    application: ApplicationData


class DecisionIn(BaseModel):
    # No reviewer_id / reviewer_role here, and extra fields are rejected:
    # identity comes from the verified token, never from what the client claims.
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "request_info"]
    notes: str = Field(default="", max_length=2_000)


def create_app(settings: ApiSettings | None = None, chat_llm_factory=None) -> FastAPI:
    settings = settings or ApiSettings()
    db = AppDB(settings.app_db_path)
    graph = build_graph(make_checkpointer(settings.checkpoint_db_path))

    # FastAPI 0.165 telemetry + opentelemetry>=1.46 get_logger() signature clash; logs hook off
    app = FastAPI(title="KYC Agent API", telemetry={"logs": False})
    app.state.settings = settings
    app.state.db = db
    app.state.graph = graph

    # --- demo-only protections (no-ops unless demo_mode) ---
    per_ip = SlidingWindowLimiter(settings.demo_cases_per_hour_per_ip, 3600)
    overall = SlidingWindowLimiter(settings.demo_cases_per_day_total, 86400)

    def throttle(request: Request) -> None:
        if not settings.demo_mode:
            return
        # Behind a proxy the real client is the first X-Forwarded-For hop. Spoofable when
        # NOT behind a trusted proxy, which is why the global cap below also exists.
        ip = client_ip(request)
        if not overall.allow():
            raise HTTPException(429, "Demo capacity reached for today; please try tomorrow",
                                headers={"Retry-After": str(overall.retry_after())})
        if not per_ip.allow(ip):
            raise HTTPException(429, "Demo rate limit reached; please try again later",
                                headers={"Retry-After": str(per_ip.retry_after(ip))})

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            # Our strict CSP is for the UI only: /docs (Swagger) loads its assets from a CDN.
            if name == "Content-Security-Policy" and not request.url.path.startswith("/ui"):
                continue
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/ui"):
            # Always revalidate the demo UI, so an updated page never runs with a stale script.
            response.headers["Cache-Control"] = "no-cache"
        return response

    def cfg(case_id: str) -> dict:
        return {"configurable": {"thread_id": case_id}}

    def record_outcome(case_id: str, result: dict) -> str:
        """Persist where the workflow ended up and write the matching audit event."""
        if "__interrupt__" in result:
            payload = result["__interrupt__"][0].value
            db.set_case_state(case_id, "pending_review", payload["review_type"], payload)
            db.record_event(case_id, *SYSTEM, "case_paused_for_review",
                            {"review_type": payload["review_type"], "reasons": payload["reasons"]})
            return "pending_review"
        db.set_case_state(case_id, result["status"])
        db.record_event(case_id, *SYSTEM, "case_completed", {"status": result["status"]})
        return result["status"]

    # NOTE: plain `def` (not async): graph.invoke blocks, so FastAPI runs these in a threadpool.

    def run_new_case(actor_id: str, actor_role: str, ocr_text: str, application) -> tuple[str, str]:
        """Shared by the staff API and the customer assistant, so both take the SAME path."""
        case_id = f"CASE-{uuid.uuid4().hex[:10].upper()}"
        db.create_case(case_id, created_by=actor_id)
        db.record_event(case_id, actor_id, actor_role, "case_submitted", {})
        try:
            result = graph.invoke(
                {"case_id": case_id, "ocr_text": ocr_text,
                 "application": application, "audit_log": []},
                cfg(case_id),
            )
        except Exception as exc:
            logger.exception("workflow failed for %s", case_id)
            db.set_case_state(case_id, "error")
            db.record_event(case_id, *SYSTEM, "case_error", {"error_type": type(exc).__name__})
            raise RuntimeError("Case processing failed") from exc
        return case_id, record_outcome(case_id, result)

    def finding_codes(case_id: str) -> set[str]:
        values = graph.get_state(cfg(case_id)).values or {}
        return {f.code for f in values.get("findings", [])}

    @app.post("/cases", status_code=201)
    def submit_case(body: NewCase, p: Principal = Depends(require_roles("submitter")),
                    _: None = Depends(throttle)):
        try:
            case_id, status = run_new_case(p.user_id, p.role, body.ocr_text, body.application)
        except RuntimeError:
            raise HTTPException(500, "Case processing failed") from None
        return {"case_id": case_id, "status": status}

    # How each outcome was reached, for the "all cases" table. Derived from the status, so it
    # cannot disagree with it: only a reviewer's decision counts as manual.
    handled_by = {"approved_by_reviewer": "human", "rejected_by_reviewer": "human",
                  "pending_review": "waiting for human", "awaiting_customer_info": "waiting for customer",
                  "error": "error"}

    @app.get("/cases")
    def list_all_cases(limit: int = 100,
                       p: Principal = Depends(require_roles("submitter", "analyst", "senior_analyst", "auditor"))):
        """Every case, automatic and manual, newest first. A submitter sees only their own."""
        rows = db.list_cases(limit=max(1, min(limit, 200)),
                             created_by=p.user_id if p.role == "submitter" else None)
        return [{**r, "handled_by": handled_by.get(r["status"], "automatic")} for r in rows]

    @app.get("/reviews/pending")
    def pending_reviews(_: Principal = Depends(require_roles("analyst", "senior_analyst"))):
        items = []
        for row in db.list_pending():
            payload = json.loads(row["pending_payload"])
            items.append({
                "case_id": row["case_id"],
                "review_type": row["review_type"],
                "created_at": row["created_at"],
                "reasons": payload["reasons"],
                "summary_headline": payload["summary_headline"],
            })
        return items

    @app.get("/cases/{case_id}")
    def get_case(case_id: str,
                 p: Principal = Depends(require_roles("submitter", "analyst", "senior_analyst", "auditor"))):
        case = db.get_case(case_id)
        # A submitter may only see their own cases; answer 404, not 403, to avoid leaking existence.
        if case is None or (p.role == "submitter" and case["created_by"] != p.user_id):
            raise HTTPException(404, "Case not found")
        return {"case_id": case_id, "status": case["status"],
                "review_type": case["review_type"], "updated_at": case["updated_at"]}

    @app.get("/cases/{case_id}/details")
    def case_details(case_id: str,
                     p: Principal = Depends(require_roles("submitter", "analyst", "senior_analyst", "auditor"))):
        """Everything the workflow decided and why, read from the checkpointed graph state."""
        case = db.get_case(case_id)
        if case is None or (p.role == "submitter" and case["created_by"] != p.user_id):
            raise HTTPException(404, "Case not found")
        values = graph.get_state(cfg(case_id)).values or {}
        out = {"case_id": case_id, "status": case["status"], "review_type": case["review_type"],
               "updated_at": case["updated_at"],
               **{k: to_jsonable_python(values.get(k)) for k in
                  ("missing_fields", "findings", "hits", "risk", "summary", "summary_source",
                   "audit_log")}}
        # Personal data only for roles that must verify the document; least privilege.
        if p.role in ("analyst", "senior_analyst"):
            out["identity"] = to_jsonable_python(values.get("identity"))
        return out

    @app.get("/cases/{case_id}/audit")
    def case_audit(case_id: str, _: Principal = Depends(require_roles("auditor", "senior_analyst"))):
        if db.get_case(case_id) is None:
            raise HTTPException(404, "Case not found")
        return db.audit_trail(case_id)

    @app.post("/reviews/{case_id}/decision")
    def decide(case_id: str, body: DecisionIn,
               p: Principal = Depends(require_roles("analyst", "senior_analyst"))):
        case = db.get_case(case_id)
        if case is None:
            raise HTTPException(404, "Case not found")
        if case["status"] != "pending_review":
            raise HTTPException(409, f"Case is not awaiting review (status: {case['status']})")

        raw = {"decision": body.decision, "notes": body.notes,
               "reviewer_id": p.user_id, "reviewer_role": p.role}

        # 1) Validate BEFORE touching the workflow. A refused attempt is itself audited.
        try:
            validate_decision(case["review_type"], raw)
        except DecisionRefused as exc:
            db.record_event(case_id, p.user_id, p.role, "decision_refused",
                            {"attempted": body.decision, "reason": str(exc)})
            raise HTTPException(422, str(exc)) from None

        # 2) Atomic claim: two reviewers can't decide the same case.
        if not db.claim_for_decision(case_id):
            raise HTTPException(409, "Another reviewer is already deciding this case")

        # 3) Resume the paused workflow.
        try:
            result = graph.invoke(Command(resume=raw), cfg(case_id))
        except Exception as exc:
            logger.exception("resume failed for %s", case_id)
            db.release_claim(case_id)
            db.record_event(case_id, p.user_id, p.role, "decision_error",
                            {"error_type": type(exc).__name__})
            raise HTTPException(500, "Could not apply the decision; the case is back in the queue") from None
        if "__interrupt__" in result:  # defensive: should be impossible after pre-validation
            db.release_claim(case_id)
            raise HTTPException(500, "Workflow asked for input again; the case is back in the queue")

        db.set_case_state(case_id, result["status"])
        db.record_event(case_id, p.user_id, p.role, "decision_accepted",
                        {"decision": body.decision, "notes": body.notes,
                         "final_status": result["status"]})
        return {"case_id": case_id, "status": result["status"]}

    @app.get("/handoffs")
    def list_handoffs(_: Principal = Depends(require_roles("analyst", "senior_analyst"))):
        """Customers who asked for a human. (A real system would open a ticket.)"""
        return db.list_handoffs()

    register_customer(app, settings, db, run_new_case, finding_codes, chat_llm_factory)

    if settings.demo_mode:
        register_demo(app, settings.jwt_secret)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/ui/chat.html")

    app.mount("/ui", StaticFiles(directory=WEB_DIR, html=True), name="ui")
    return app
