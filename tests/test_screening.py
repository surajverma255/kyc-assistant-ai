from datetime import date

from kyc_agent.schemas import DocumentType, ExtractedIdentity
from kyc_agent.screening import HitStrength, get_watchlist, screen_identity


def hits_for(name: str, dob: date | None) -> dict:
    identity = ExtractedIdentity(
        document_type=DocumentType.PASSPORT, full_name=name, date_of_birth=dob
    )
    return {h.entry_id: h.strength for h in screen_identity(identity, get_watchlist())}


def test_exact_name_and_dob_is_confirmed_candidate():
    assert hits_for("VIKTOR ALEXEYEVICH MOROZOV", date(1968, 5, 2))["W-0001"] == HitStrength.CONFIRMED_CANDIDATE


def test_alias_match():
    assert hits_for("VICTOR MOROZOFF", date(1968, 5, 2))["W-0001"] == HitStrength.CONFIRMED_CANDIDATE


def test_word_order_does_not_matter():
    assert hits_for("MOROZOV VIKTOR", date(1968, 5, 2))["W-0001"] == HitStrength.CONFIRMED_CANDIDATE


def test_ocr_noise_still_matches():
    assert "W-0001" in hits_for("VlKTOR MOROZOV", date(1968, 5, 2))


def test_namesake_with_different_dob_is_discounted():
    assert hits_for("ANITA SHARMA", date(1991, 3, 14))["W-0003"] == HitStrength.DISCOUNTED


def test_unknown_dob_is_only_potential():
    assert hits_for("VIKTOR MOROZOV", None)["W-0001"] == HitStrength.POTENTIAL


def test_year_only_listed_dob_matches():
    assert hits_for("MOHAMMAD AL RASHID", date(1972, 6, 15))["W-0002"] == HitStrength.CONFIRMED_CANDIDATE


def test_unrelated_name_has_no_hits():
    assert hits_for("RAHUL VERMA", date(1985, 7, 22)) == {}