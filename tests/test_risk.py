from kyc_agent.risk import ApplicationData, RiskRating, assess_risk


def app(**overrides) -> ApplicationData:
    base = dict(country_of_residence="IN", occupation_category="salaried",
                declared_pep=False, source_of_funds_provided=True,
                expected_monthly_volume_inr=50_000, channel="in_branch")
    base.update(overrides)
    return ApplicationData(**base)


def test_baseline_is_low():
    r = assess_risk(app())
    assert r.score == 0 and r.rating == RiskRating.LOW and not r.edd_required


def test_score_30_is_medium_boundary():
    r = assess_risk(app(country_of_residence="XA"))
    assert r.score == 30 and r.rating == RiskRating.MEDIUM


def test_score_60_is_high_boundary():
    r = assess_risk(app(country_of_residence="XA", occupation_category="cash_intensive_business",
                        source_of_funds_provided=False))
    assert r.score == 60 and r.rating == RiskRating.HIGH and r.edd_required


def test_score_is_capped_at_100():
    r = assess_risk(app(country_of_residence="XA", occupation_category="cash_intensive_business",
                        declared_pep=True, source_of_funds_provided=False,
                        expected_monthly_volume_inr=5_000_000, channel="digital_remote"))
    assert r.score == 100


def test_pep_forces_edd_even_when_rating_is_only_medium():
    r = assess_risk(app(declared_pep=True))
    assert r.rating == RiskRating.MEDIUM and r.edd_required


def test_unlisted_country_adds_no_points():
    assert all(f.name != "country_risk" for f in assess_risk(app()).factors)


def test_factor_points_explain_the_score():
    r = assess_risk(app(channel="digital_remote", expected_monthly_volume_inr=1_500_000))
    assert sum(f.points for f in r.factors) == r.score == 35
