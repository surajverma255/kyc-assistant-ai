"""Customer-facing endpoints: chat, document upload, and the customer's own state.

Only the `customer` role may call these, and the customer id always comes from the
verified token. Staff roles cannot use them and customers cannot reach any staff endpoint.
"""
import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from kyc_agent.api.auth import Principal, require_roles
from kyc_agent.api.ratelimit import SlidingWindowLimiter, client_ip
from kyc_agent.customer_agent import (REQUIRED_FIELDS, AgentDeps, AssistantUnavailable,
                                      CustomerAssistant)
from kyc_agent.customer_view import customer_status
from kyc_agent.ocr import MAX_BYTES, BadUpload, OcrUnavailable, extract_text
from kyc_agent.risk import ApplicationData

logger = logging.getLogger(__name__)


class GeneratedDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4000)


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=1000)


def register_customer(app: FastAPI, settings, db, run_new_case, finding_codes, llm_factory=None):
    if llm_factory is None:
        def llm_factory():
            from kyc_agent.llm import get_llm  # imported lazily: tests never need a real model
            return get_llm()

    def process_case(customer_id: str, ocr_text: str, application: dict):
        return run_new_case(customer_id, "customer", ocr_text, ApplicationData.model_validate(application))

    assistant = CustomerAssistant(
        AgentDeps(db=db, process_case=process_case, finding_codes=finding_codes,
                  max_cases=settings.customer_max_cases),
        llm_factory)

    # Always on: a customer cannot hammer the model or the OCR engine.
    chat_per_customer = SlidingWindowLimiter(30, 600)
    upload_per_customer = SlidingWindowLimiter(10, 3600)
    # Demo only: protect the free LLM quota from a public link.
    chat_per_ip = SlidingWindowLimiter(settings.demo_chat_messages_per_hour_per_ip, 3600)
    chat_total = SlidingWindowLimiter(settings.demo_chat_messages_per_day_total, 86400)

    def too_many(limiter, key, text):
        return HTTPException(429, text, headers={"Retry-After": str(limiter.retry_after(key))})

    def chat_throttle(request: Request, p: Principal = Depends(require_roles("customer"))) -> Principal:
        if settings.demo_mode:
            if not chat_total.allow():
                raise too_many(chat_total, "*", "Demo capacity reached for today; please try tomorrow")
            if not chat_per_ip.allow(client_ip(request)):
                raise too_many(chat_per_ip, client_ip(request), "Demo rate limit reached; please try later")
        if not chat_per_customer.allow(p.user_id):
            raise too_many(chat_per_customer, p.user_id, "You're sending messages very quickly. Please wait a moment.")
        return p

    @app.post("/customer/chat")
    def chat(body: ChatIn, p: Principal = Depends(chat_throttle)):
        try:
            turn = assistant.reply(p.user_id, body.message)
        except AssistantUnavailable:
            raise HTTPException(503, "The assistant is temporarily unavailable. Please try again.") from None
        return {"reply": turn.reply, "steps": turn.steps}

    @app.post("/customer/upload")
    async def upload(request: Request, p: Principal = Depends(require_roles("customer"))):
        if not upload_per_customer.allow(p.user_id):
            raise too_many(upload_per_customer, p.user_id, "Too many uploads. Please try again later.")
        if int(request.headers.get("content-length") or 0) > MAX_BYTES:
            raise HTTPException(413, "The file is too large (maximum 2 MB).")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_BYTES:
                raise HTTPException(413, "The file is too large (maximum 2 MB).")
        try:
            text = await run_in_threadpool(extract_text, bytes(data))
        except BadUpload as exc:
            raise HTTPException(400, str(exc)) from None
        except OcrUnavailable:
            raise HTTPException(503, "Document reading is temporarily unavailable.") from None
        # Only the extracted text is kept. It goes to the KYC workflow, never to the chat model.
        db.save_document_text(p.user_id, text)
        return {"ok": True, "message": "Document received."}

    if settings.demo_mode:
        # Demo only. The page's fake-document generator already holds the document as text, so it sends
        # that instead of a picture: instant, and no OCR memory spike on a small free host. It goes through
        # exactly the same workflow afterwards. The endpoint does not exist when demo mode is off.
        @app.post("/customer/upload-generated")
        def upload_generated(body: GeneratedDoc, p: Principal = Depends(require_roles("customer"))):
            if not upload_per_customer.allow(p.user_id):
                raise too_many(upload_per_customer, p.user_id, "Too many uploads. Please try again later.")
            db.save_document_text(p.user_id, body.text)
            return {"ok": True, "message": "Document received."}

    @app.get("/customer/state")
    def state(p: Principal = Depends(require_roles("customer"))):
        draft = db.get_draft(p.user_id)
        case = db.latest_case_for(p.user_id)
        status = customer_status(case["status"] if case else None,
                                 finding_codes(case["case_id"]) if case else ())
        return {
            "document_uploaded": bool(draft["ocr_text"]),
            "details": draft["application"],
            "details_missing": [f for f in REQUIRED_FIELDS if f not in draft["application"]],
            "reference": case["case_id"] if case else None,
            "status": status,
            "messages": db.recent_messages(p.user_id, 50),
        }
