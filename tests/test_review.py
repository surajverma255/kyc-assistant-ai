import pytest
from pydantic import ValidationError

from kyc_agent.review import DecisionRefused, ReviewDecision, check_policy, validate_decision


def d(**overrides) -> ReviewDecision:
    base = dict(decision="approve", reviewer_id="r1", reviewer_role="analyst", notes="")
    base.update(overrides)
    return ReviewDecision(**base)


def test_reject_requires_notes():
    with pytest.raises(ValidationError):
        d(decision="reject")


def test_request_info_requires_notes():
    with pytest.raises(ValidationError):
        d(decision="request_info")


def test_approve_without_notes_is_fine():
    d()


def test_analyst_cannot_approve_enhanced():
    with pytest.raises(ValueError):
        check_policy("enhanced", d())


def test_senior_can_approve_enhanced():
    check_policy("enhanced", d(reviewer_role="senior_analyst"))


def test_analyst_can_reject_enhanced():
    check_policy("enhanced", d(decision="reject", notes="adverse media found"))


def test_analyst_can_approve_standard():
    check_policy("standard", d())


ANALYST_APPROVE = {"decision": "approve", "reviewer_id": "r1", "reviewer_role": "analyst"}


def test_validate_decision_refuses_analyst_enhanced_approval():
    with pytest.raises(DecisionRefused):
        validate_decision("enhanced", ANALYST_APPROVE)


def test_validate_decision_reports_missing_notes_readably():
    with pytest.raises(DecisionRefused, match="notes are required"):
        validate_decision("standard", {**ANALYST_APPROVE, "decision": "reject"})


def test_validate_decision_accepts_valid_decision():
    ok = validate_decision("enhanced", {**ANALYST_APPROVE, "reviewer_role": "senior_analyst"})
    assert ok.decision == "approve"
