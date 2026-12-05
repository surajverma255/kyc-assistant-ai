from kyc_agent.graph import graph

CASES = {
    "clean_namesake": "PASSPORT\nSurname: SHARMA\nGiven names: ANITA\nDOB: 14 MAR 1991\n"
                      "Passport No: Z1234567\nDate of issue: 02 JAN 2020\nDate of expiry: 01 JAN 2030",
    "sanctioned": "PASSPORT\nSurname: MOROZOV\nGiven names: VIKTOR\nDOB: 02 MAY 1968\n"
                  "Passport No: P1234567\nDate of issue: 01 JAN 2021\nDate of expiry: 01 JAN 2031",
    "sanctioned_ocr": "PASSPORT\nSurname: MOROZOV\nGiven names: VlKTOR\nDOB: 02 MAY 1968\n"
                      "Passport No: P1234567\nDate of issue: 01 JAN 2021\nDate of expiry: 01 JAN 2031",
    "alias_no_dob": "PASSPORT\nSurname: MOROZOFF\nGiven names: VICTOR\n"
                    "Passport No: P7654321\nDate of issue: 01 JAN 2021\nDate of expiry: 01 JAN 2031",
}

for name, text in CASES.items():
    result = graph.invoke({"case_id": name, "ocr_text": text, "audit_log": []})
    print(f"\n{name}: {result['status']}")
    for line in result["audit_log"]:
        print("  -", line)