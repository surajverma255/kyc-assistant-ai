from kyc_agent.graph import graph

COMPLETE = (
    "PASSPORT\nSurname: SHARMA\nGiven names: ANITA\nDate of birth: 14 MAR 1991\n"
    "Passport No: Z1234567\nDate of expiry: 01 JAN 2030"
)
INCOMPLETE = "NATIONAL ID CARD\nName: RAHUL VERMA\nDOB: 22/07/1985\nID: 4455-6677-8899"

for case_id, text in [("CASE-001", COMPLETE), ("CASE-002", INCOMPLETE)]:
    result = graph.invoke({"case_id": case_id, "ocr_text": text, "audit_log": []})
    print(f"\n{case_id}: status={result['status']}")
    for line in result["audit_log"]:
        print("  -", line)

# Bonus: print the graph structure as Mermaid text
print("\n", graph.get_graph().draw_mermaid())