from sample_cases import DOC, app

from kyc_agent.checkpointing import make_checkpointer
from kyc_agent.graph import build_graph

graph = build_graph(make_checkpointer())

CASES = {
    "CASE-101": app(declared_pep=True),                                   # enhanced review
    "CASE-102": app(channel="digital_remote", expected_monthly_volume_inr=1_500_000),  # standard review
    "CASE-103": app(),                                                    # auto-approve
}

for case_id, application in CASES.items():
    config = {"configurable": {"thread_id": case_id}}
    result = graph.invoke(
        {"case_id": case_id, "ocr_text": DOC, "application": application, "audit_log": []},
        config,
    )
    if "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        print(f"{case_id}: PAUSED for {payload['review_type']} review, reasons={payload['reasons']}")
    else:
        print(f"{case_id}: finished with {result['status']}")

print("\nStop here. Run step7_resume.py in a NEW process.")