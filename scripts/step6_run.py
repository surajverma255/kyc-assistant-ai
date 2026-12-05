from kyc_agent.graph import graph
from kyc_agent.risk import ApplicationData

DOC = ("PASSPORT\nSurname: SHARMA\nGiven names: ANITA\nDOB: 14 MAR 1991\n"
       "Passport No: Z1234567\nDate of issue: 02 JAN 2020\nDate of expiry: 01 JAN 2030")
SANCTIONED = ("PASSPORT\nSurname: MOROZOV\nGiven names: VIKTOR\nDOB: 02 MAY 1968\n"
              "Passport No: P1234567\nDate of issue: 01 JAN 2021\nDate of expiry: 01 JAN 2031")


def app(**overrides) -> ApplicationData:
    base = dict(country_of_residence="IN", occupation_category="salaried",
                declared_pep=False, source_of_funds_provided=True,
                expected_monthly_volume_inr=50_000, channel="in_branch")
    base.update(overrides)
    return ApplicationData(**base)


CASES = {
    "low_risk": (DOC, app()),
    "medium_risk": (DOC, app(channel="digital_remote", expected_monthly_volume_inr=1_500_000)),
    "declared_pep": (DOC, app(declared_pep=True)),
    "high_risk": (DOC, app(country_of_residence="XA", occupation_category="cash_intensive_business",
                           source_of_funds_provided=False, channel="digital_remote",
                           expected_monthly_volume_inr=1_500_000)),
    "sanctioned": (SANCTIONED, app()),
}

for name, (text, application) in CASES.items():
    result = graph.invoke({"case_id": name, "ocr_text": text,
                           "application": application, "audit_log": []})
    print(f"\n=== {name}: {result['status']}")
    if "risk" in result:
        print(f"risk: {result['risk'].score} ({result['risk'].rating.value})")
        s = result["summary"]
        print(f"summary [{result['summary_source']}]: {s.headline}")
        for p in s.key_points:
            print("   *", p)
    for line in result["audit_log"]:
        print("  -", line)