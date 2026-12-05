from datetime import date

from kyc_agent.rules import Severity, validate_identity
from kyc_agent.schemas import DocumentType, ExtractedIdentity

TODAY = date(2026, 12, 5)


def make(**overrides) -> ExtractedIdentity:
    base = dict(
        document_type=DocumentType.PASSPORT,
        full_name="ANITA SHARMA",
        date_of_birth=date(1991, 3, 14),
        id_number="Z1234567",
        issue_date=date(2020, 1, 2),
        expiry_date=date(2030, 1, 1),
        nationality="INDIAN",
    )
    base.update(overrides)
    return ExtractedIdentity(**base)


def codes(identity) -> set[str]:
    return {f.code for f in validate_identity(identity, today=TODAY)}


def test_clean_document_has_no_findings():
    assert codes(make()) == set()


def test_expired_is_hard_fail():
    findings = validate_identity(make(expiry_date=date(2020, 1, 1)), today=TODAY)
    assert any(f.code == "DOC_EXPIRED" and f.severity == Severity.HARD_FAIL for f in findings)


def test_turning_18_today_is_allowed():
    assert "UNDERAGE" not in codes(make(date_of_birth=date(2008, 12, 5)))


def test_one_day_short_of_18_is_underage():
    assert "UNDERAGE" in codes(make(date_of_birth=date(2008, 12, 6)))


def test_bad_passport_format_is_flagged():
    assert "ID_FORMAT" in codes(make(id_number="12345"))


def test_national_id_separators_are_normalised():
    ident = make(document_type=DocumentType.NATIONAL_ID, id_number="4455-6677-8899")
    assert "ID_FORMAT" not in codes(ident)


def test_ocr_noise_in_name_is_flagged():
    assert "NAME_OCR_NOISE" in codes(make(full_name="ANlTA SHARMA"))