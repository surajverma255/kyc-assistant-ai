"""Public-demo helpers. Mounted ONLY when settings.demo_mode is true.

Why this exists: recruiters should be able to click through the product without
creating accounts. That is acceptable for synthetic data and never for real data, so it
is a separate, default-off module with its own limits, not a relaxation of the real auth.
"""
import uuid

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from kyc_agent.api.auth import issue_token
from kyc_agent.evals import load_cases

PERSONAS = {
    "intake":  ("demo-intake", "submitter",      "Intake officer", "Submits cases"),
    "analyst": ("demo-analyst", "analyst",       "Analyst", "Reviews standard cases; cannot approve enhanced ones"),
    "senior":  ("demo-senior", "senior_analyst", "Senior analyst", "Can approve enhanced due diligence cases"),
    "auditor": ("demo-auditor", "auditor",       "Auditor", "Read-only: cases and audit trail"),
}


class LoginIn(BaseModel):
    persona: str


def register_demo(app: FastAPI, jwt_secret: str) -> None:
    @app.get("/demo/personas")
    def personas():
        return [{"key": k, "user_id": u, "role": r, "title": t, "can": c}
                for k, (u, r, t, c) in PERSONAS.items()]

    @app.post("/demo/login")
    def login(body: LoginIn):
        if body.persona == "customer":
            # Every visitor is a different customer, so demo users never see each other's data.
            user_id, role = f"demo-cust-{uuid.uuid4().hex[:8]}", "customer"
        elif body.persona in PERSONAS:
            user_id, role, _, _ = PERSONAS[body.persona]
        else:
            raise HTTPException(404, "Unknown persona")
        # Short-lived on purpose: a leaked demo token is worth little.
        return {"token": issue_token(user_id, role, jwt_secret, minutes=60 if role == "customer" else 30),
                "user_id": user_id, "role": role}

    @app.get("/demo/samples")
    def samples():
        """The same synthetic golden cases that the evals use."""
        return [{"id": c["id"], "description": c["description"], "ocr_text": c["ocr_text"],
                 "application": c["application"], "expected_status": c["expected_status"]}
                for c in load_cases()]
