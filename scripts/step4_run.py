from kyc_agent.graph import graph

CASES = {
    "clean": "PASSPORT\nSurname: SHARMA\nGiven names: ANITA\nDOB: 14 MAR 1991\n"
             "Passport No: Z1234567\nDate of issue: 02 JAN 2020\nDate of expiry: 01 JAN 2030",
    "expired": "PASSPORT\nSurname: VERMA\nGiven names: RAHUL\nDOB: 22 JUL 1985\n"
               "Passport No: K7654321\nDate of issue: 01 JAN 2010\nDate of expiry: 01 JAN 2020",
    "underage": "PASSPORT\nSurname: NAIR\nGiven names: PRIYA\nDOB: 10 JUN 2012\n"
                "Passport No: M1122334\nDate of issue: 01 JAN 2022\nDate of expiry: 01 JAN 2032",
    "ocr_noise": "PASSPORT\nSurname: SHARMA\nGiven names: ANlTA\nDOB: 14 MAR 1991\n"
                 "Passport No: Z1234567\nDate of issue: 02 JAN 2020\nDate of expiry: 01 JAN 2030",
}

for name, text in CASES.items():
    result = graph.invoke({"case_id": name, "ocr_text": text, "audit_log": []})
    print(f"\n{name}: {result['status']}")
    for line in result["audit_log"]:
        print("  -", line)