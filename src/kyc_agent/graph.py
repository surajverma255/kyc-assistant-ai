import operator
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from kyc_agent.explain import CaseSummary, build_facts, summarize_case
from kyc_agent.extraction import extract_identity
from kyc_agent.guardrails import injection_findings
from kyc_agent.risk import ApplicationData, RiskAssessment, RiskRating, assess_risk
from kyc_agent.rules import Finding, Severity, validate_identity
from kyc_agent.schemas import ExtractedIdentity
from kyc_agent.screening import HitStrength, ScreeningHit, get_watchlist, screen_identity
from langgraph.types import interrupt

from kyc_agent.review import DecisionRefused, ReviewDecision, validate_decision


class KYCState(TypedDict, total=False):
    case_id: str
    ocr_text: str
    application: ApplicationData
    identity: ExtractedIdentity
    missing_fields: list[str]
    findings: list[Finding]
    hits: list[ScreeningHit]
    risk: RiskAssessment
    summary: CaseSummary
    summary_source: str
    status: str
    audit_log: Annotated[list[str], operator.add]
    decision: ReviewDecision


def extract_node(state: KYCState) -> dict:
    identity = extract_identity(state["ocr_text"])
    return {"identity": identity,
            "audit_log": [f"extract: document_type={identity.document_type.value}"]}


def completeness_node(state: KYCState) -> dict:
    missing = state["identity"].missing_fields()
    return {"missing_fields": missing, "audit_log": [f"completeness: missing={missing}"]}


def validate_node(state: KYCState) -> dict:
    findings = validate_identity(state["identity"]) + injection_findings(state["ocr_text"])
    return {"findings": findings,
            "audit_log": [f"validate: findings={[f.code for f in findings]}"]}


def route_after_validation(state: KYCState) -> Literal["reject_case", "screen"]:
    if any(f.severity == Severity.HARD_FAIL for f in state["findings"]):
        return "reject_case"
    return "screen"


def screen_node(state: KYCState) -> dict:
    hits = screen_identity(state["identity"], get_watchlist())
    summary = [(h.entry_id, h.strength.value, h.score) for h in hits]
    return {"hits": hits, "audit_log": [f"screen: hits={summary}"]}


def route_after_screening(state: KYCState) -> Literal["escalate_compliance", "risk_score"]:
    if any(h.strength == HitStrength.CONFIRMED_CANDIDATE for h in state["hits"]):
        return "escalate_compliance"
    return "risk_score"


def risk_node(state: KYCState) -> dict:
    a = assess_risk(state["application"])
    return {"risk": a,
            "audit_log": [f"risk: score={a.score} rating={a.rating.value} edd={a.edd_required}"]}


def summary_node(state: KYCState) -> dict:
    facts = build_facts(state)
    facts["routing"] = routing_info(state)
    summary, source = summarize_case(facts)
    return {"summary": summary, "summary_source": source,
            "audit_log": [f"summary: generated_by={source}"]}


def route_after_summary(
    state: KYCState,
) -> Literal["enhanced_due_diligence", "manual_review", "auto_approve"]:
    risk = state["risk"]
    if risk.edd_required:
        return "enhanced_due_diligence"
    needs_review = (
        state["missing_fields"]
        or state["findings"]
        or any(h.strength == HitStrength.POTENTIAL for h in state["hits"])
        or risk.rating == RiskRating.MEDIUM
    )
    return "manual_review" if needs_review else "auto_approve"


def reject_case_node(state: KYCState) -> dict:
    reasons = [f.code for f in state["findings"] if f.severity == Severity.HARD_FAIL]
    return {"status": "rejected", "audit_log": [f"rejected: {reasons}"]}


def escalate_compliance_node(state: KYCState) -> dict:
    ids = [h.entry_id for h in state["hits"] if h.strength == HitStrength.CONFIRMED_CANDIDATE]
    return {"status": "escalated_compliance",
            "audit_log": [f"escalated to compliance officer: watchlist entries {ids}"]}


def edd_node(state: KYCState) -> dict:
    names = [f.name for f in state["risk"].factors]
    return {"status": "needs_edd",
            "audit_log": [f"enhanced due diligence required: factors={names}"]}


def manual_review_node(state: KYCState) -> dict:
    return {"status": "needs_review",
            "audit_log": [f"manual review: {review_reasons(state)}"]}


def auto_approve_node(state: KYCState) -> dict:
    return {"status": "auto_approved", "audit_log": ["low risk, no flags: auto-approved"]}


def review_reasons(state: KYCState) -> list[str]:
    return (
        state["missing_fields"]
        + [f.code for f in state["findings"]]
        + [h.entry_id for h in state["hits"] if h.strength == HitStrength.POTENTIAL]
        + (["risk_medium"] if state["risk"].rating == RiskRating.MEDIUM else [])
    )


def routing_info(state: KYCState) -> dict:
    """What the rules decided and why. Computed by code, explained by the LLM."""
    outcome = route_after_summary(state)
    if outcome == "enhanced_due_diligence":
        reasons = [f.name for f in state["risk"].factors]
    elif outcome == "manual_review":
        reasons = review_reasons(state)
    else:
        reasons = []
    return {"outcome": outcome, "reasons": reasons}

def human_review_node(state: KYCState) -> dict:
    # On resume this WHOLE function re-runs from the top, so everything above
    # interrupt() must be free of side effects.
    review_type = "enhanced" if state["risk"].edd_required else "standard"
    payload = {  # must be JSON-serializable
        "case_id": state["case_id"],
        "review_type": review_type,
        "reasons": routing_info(state)["reasons"],
        "risk_score": state["risk"].score,
        "risk_rating": state["risk"].rating.value,
        "summary_headline": state["summary"].headline,
        "key_points": state["summary"].key_points,
        "allowed_decisions": ["approve", "reject", "request_info"],
        "error": None,
    }

    refused: list[str] = []
    while True:
        raw = interrupt(payload)  # graph pauses here until a reviewer resumes it
        try:
            decision = validate_decision(review_type, raw)
            break
        except DecisionRefused as exc:
            refused.append(str(exc))
            payload = {**payload, "error": str(exc)}  # ask again, showing why

    status = {
        "approve": "approved_by_reviewer",
        "reject": "rejected_by_reviewer",
        "request_info": "awaiting_customer_info",
    }[decision.decision]
    return {
        "decision": decision,
        "status": status,
        "audit_log": [f"refused decision attempt: {msg}" for msg in refused]
        + [
            f"human review ({review_type}): {decision.decision} by "
            f"{decision.reviewer_id} ({decision.reviewer_role})"
        ],
    }

def build_graph(checkpointer=None):
    b = StateGraph(KYCState)
    b.add_node("extract", extract_node)
    b.add_node("completeness", completeness_node)
    b.add_node("validate", validate_node)
    b.add_node("screen", screen_node)
    b.add_node("risk_score", risk_node)
    b.add_node("summary", summary_node)
    b.add_node("reject_case", reject_case_node)
    b.add_node("escalate_compliance", escalate_compliance_node)
    b.add_node("enhanced_due_diligence", edd_node)
    b.add_node("manual_review", manual_review_node)
    b.add_node("human_review", human_review_node)
    b.add_node("auto_approve", auto_approve_node)

    b.add_edge(START, "extract")
    b.add_edge("extract", "completeness")
    b.add_edge("completeness", "validate")
    b.add_conditional_edges("validate", route_after_validation,
                            {"reject_case": "reject_case", "screen": "screen"})
    b.add_conditional_edges("screen", route_after_screening,
                            {"escalate_compliance": "escalate_compliance",
                             "risk_score": "risk_score"})
    b.add_edge("risk_score", "summary")
    b.add_conditional_edges("summary", route_after_summary,
                            {"enhanced_due_diligence": "enhanced_due_diligence",
                             "manual_review": "manual_review",
                             "auto_approve": "auto_approve"})
    b.add_edge("enhanced_due_diligence", "human_review")
    b.add_edge("manual_review", "human_review")
    for terminal in ("reject_case", "escalate_compliance", "human_review", "auto_approve"):
        b.add_edge(terminal, END)
    return b.compile(checkpointer=checkpointer)


graph = build_graph()