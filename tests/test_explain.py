import json

from kyc_agent.explain import build_facts, fallback_summary
from kyc_agent.risk import ApplicationData, assess_risk
from kyc_agent.screening import HitStrength, ScreeningHit


def make_state():
    application = ApplicationData(country_of_residence="IN", occupation_category="salaried",
                                  expected_monthly_volume_inr=50_000, channel="in_branch")
    hit = ScreeningHit(entry_id="W-0003", list_source="SYNTHETIC-OFAC",
                       matched_on="ANITA SHARMA", score=100.0, dob_match=False,
                       strength=HitStrength.DISCOUNTED, reason="dob contradicts")
    return {"missing_fields": [], "findings": [], "hits": [hit], "risk": assess_risk(application)}


def test_facts_sent_to_llm_contain_no_personal_data():
    blob = json.dumps(build_facts(make_state()))
    assert "ANITA" not in blob and "SHARMA" not in blob


def test_fallback_summary_works_without_llm():
    summary = fallback_summary(build_facts(make_state()))
    assert "low" in summary.headline and summary.key_points

def test_discounted_hits_are_kept_separate_from_active_hits():
    facts = build_facts(make_state())
    assert facts["screening_hits"] == []
    assert facts["discounted_hits"][0]["entry_id"] == "W-0003"