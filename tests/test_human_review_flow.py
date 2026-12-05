"""End-to-end pause / refuse / correct / resume tests for the human review node.

No LLM is involved: we run a mini graph containing only human_review_node, with the
upstream state (risk, summary, ...) pre-filled. A fresh checkpointer on the same file
simulates a process restart.
"""
import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from kyc_agent.checkpointing import make_checkpointer
from kyc_agent.explain import CaseSummary
from kyc_agent.graph import KYCState, human_review_node
from kyc_agent.risk import ApplicationData, assess_risk

ANALYST = {"reviewer_id": "analyst-7", "reviewer_role": "analyst"}
SENIOR = {"reviewer_id": "senior-2", "reviewer_role": "senior_analyst"}


def build(db_path):
    b = StateGraph(KYCState)
    b.add_node("human_review", human_review_node)
    b.add_edge(START, "human_review")
    b.add_edge("human_review", END)
    return b.compile(checkpointer=make_checkpointer(str(db_path)))


def initial_state(case_id, **app_overrides):
    base = dict(country_of_residence="IN", occupation_category="salaried",
                expected_monthly_volume_inr=50_000, channel="in_branch")
    base.update(app_overrides)
    application = ApplicationData(**base)
    return {
        "case_id": case_id,
        "application": application,
        "missing_fields": [],
        "findings": [],
        "hits": [],
        "risk": assess_risk(application),
        "summary": CaseSummary(headline="h", key_points=["k"], suggested_checks=[]),
        "audit_log": [],
    }


def cfg(case_id):
    return {"configurable": {"thread_id": case_id}}


@pytest.fixture
def db(tmp_path):
    return tmp_path / "checkpoints.db"


def test_pause_survives_restart_and_resumes(db):
    build(db).invoke(initial_state("C1", channel="digital_remote",
                                   expected_monthly_volume_inr=1_500_000), cfg("C1"))

    restarted = build(db)  # brand-new checkpointer + connection = "new process"
    snap = restarted.get_state(cfg("C1"))
    assert snap.next == ("human_review",)
    assert snap.tasks[0].interrupts[0].value["review_type"] == "standard"

    result = restarted.invoke(Command(resume={"decision": "approve", **ANALYST}), cfg("C1"))
    assert result["status"] == "approved_by_reviewer"


def test_refused_then_corrected_decision_is_accepted_for_enhanced_case(db):
    graph = build(db)
    first = graph.invoke(initial_state("C2", declared_pep=True), cfg("C2"))
    assert first["__interrupt__"][0].value["review_type"] == "enhanced"

    refused = graph.invoke(Command(resume={"decision": "approve", **ANALYST}), cfg("C2"))
    assert "senior analyst" in refused["__interrupt__"][0].value["error"]

    done = graph.invoke(Command(resume={"decision": "approve", **SENIOR}), cfg("C2"))
    assert done["status"] == "approved_by_reviewer"
    assert any("refused decision attempt" in line for line in done["audit_log"])
    assert done["decision"].reviewer_role == "senior_analyst"


def test_missing_notes_then_corrected(db):
    graph = build(db)
    graph.invoke(initial_state("C3", channel="digital_remote",
                               expected_monthly_volume_inr=1_500_000), cfg("C3"))

    refused = graph.invoke(Command(resume={"decision": "reject", **ANALYST}), cfg("C3"))
    assert "notes are required" in refused["__interrupt__"][0].value["error"]

    done = graph.invoke(
        Command(resume={"decision": "reject", "notes": "source of funds unverified", **ANALYST}),
        cfg("C3"),
    )
    assert done["status"] == "rejected_by_reviewer"


def test_two_refusals_then_success_across_restart(db):
    graph = build(db)
    graph.invoke(initial_state("C4", declared_pep=True), cfg("C4"))
    graph.invoke(Command(resume={"decision": "approve", **ANALYST}), cfg("C4"))  # refused 1

    graph = build(db)  # restart between attempts
    second = graph.invoke(Command(resume={"decision": "reject", **ANALYST}), cfg("C4"))  # refused 2
    assert "notes are required" in second["__interrupt__"][0].value["error"]

    done = graph.invoke(Command(resume={"decision": "approve", **SENIOR}), cfg("C4"))
    assert done["status"] == "approved_by_reviewer"
    assert sum("refused decision attempt" in line for line in done["audit_log"]) == 2
