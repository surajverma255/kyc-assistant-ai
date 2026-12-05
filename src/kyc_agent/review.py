from typing import Literal

from pydantic import BaseModel, ValidationError, model_validator


class ReviewDecision(BaseModel):
    decision: Literal["approve", "reject", "request_info"]
    reviewer_id: str
    reviewer_role: Literal["analyst", "senior_analyst"]
    notes: str = ""

    @model_validator(mode="after")
    def notes_required_unless_approving(self):
        if self.decision != "approve" and not self.notes.strip():
            raise ValueError("notes are required when rejecting or requesting information")
        return self


class DecisionRefused(ValueError):
    """A reviewer decision that breaks format or policy. The message is safe to show."""


def check_policy(review_type: str, decision: ReviewDecision) -> None:
    """Four-eyes style rule, enforced in code and not left to the UI."""
    if (
        review_type == "enhanced"
        and decision.decision == "approve"
        and decision.reviewer_role != "senior_analyst"
    ):
        raise DecisionRefused("Enhanced due diligence approvals require a senior analyst")


def validate_decision(review_type: str, raw: dict) -> ReviewDecision:
    """Format check plus policy check. Raises DecisionRefused with a readable message."""
    try:
        decision = ReviewDecision.model_validate(raw)
    except ValidationError as exc:
        parts = []
        for e in exc.errors():
            msg = e["msg"].removeprefix("Value error, ")
            loc = ".".join(str(p) for p in e["loc"])
            parts.append(f"{loc}: {msg}" if loc else msg)
        raise DecisionRefused("; ".join(parts)) from exc
    check_policy(review_type, decision)
    return decision
