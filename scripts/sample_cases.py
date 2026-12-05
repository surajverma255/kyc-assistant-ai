from kyc_agent.risk import ApplicationData

DOC = ("PASSPORT\nSurname: SHARMA\nGiven names: ANITA\nDOB: 14 MAR 1991\n"
       "Passport No: Z1234567\nDate of issue: 02 JAN 2020\nDate of expiry: 01 JAN 2030")


def app(**overrides) -> ApplicationData:
    base = dict(country_of_residence="IN", occupation_category="salaried",
                declared_pep=False, source_of_funds_provided=True,
                expected_monthly_volume_inr=50_000, channel="in_branch")
    base.update(overrides)
    return ApplicationData(**base)