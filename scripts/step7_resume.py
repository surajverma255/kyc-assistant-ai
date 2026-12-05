import json

from langgraph.types import Command

from kyc_agent.checkpointing import make_checkpointer
from kyc_agent.graph import build_graph

graph = build_graph(make_checkpointer())


def cfg(case_id):
    return {"configurable": {"thread_id": case_id}}


def show_pending(case_id):
    snap = graph.get_state(cfg(case_id))
    print(f"\n{case_id}: next={snap.next} status={snap.values.get('status')}")
    for task in snap.tasks:
        for itr in task.interrupts:
            print("  pending payload:", json.dumps(itr.value, indent=2))


def submit(case_id, decision):
    result = graph.invoke(Command(resume=decision), cfg(case_id))
    if "__interrupt__" in result:
        # Refused: the case stays paused and asks again, now carrying the reason.
        print(f"{case_id}: DECISION REFUSED -> {result['__interrupt__'][0].value['error']}")
    else:
        print(f"{case_id}: -> {result['status']}")


def show_audit(case_id):
    print(f"\n--- audit trail {case_id} ---")
    for line in graph.get_state(cfg(case_id)).values["audit_log"]:
        print("  -", line)


for cid in ("CASE-101", "CASE-102", "CASE-103"):
    show_pending(cid)

print("\n--- CASE-101 (enhanced) ---")
submit("CASE-101", {"decision": "approve", "reviewer_id": "analyst-7", "reviewer_role": "analyst"})
submit("CASE-101", {"decision": "approve", "reviewer_id": "senior-2", "reviewer_role": "senior_analyst"})

print("\n--- CASE-102 (standard) ---")
submit("CASE-102", {"decision": "reject", "reviewer_id": "analyst-7", "reviewer_role": "analyst"})
submit("CASE-102", {"decision": "reject", "reviewer_id": "analyst-7", "reviewer_role": "analyst",
                    "notes": "Source of funds could not be verified"})

show_audit("CASE-101")
show_audit("CASE-102")
