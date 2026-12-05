import re
from datetime import date
from enum import Enum

from pydantic import BaseModel

from kyc_agent.schemas import DocumentType, ExtractedIdentity

MIN_AGE = 18
MAX_PLAUSIBLE_AGE = 110


class Severity(str, Enum):
    REVIEW = "review"        # suspicious: a human should look
    HARD_FAIL = "hard_fail"  # policy violation: cannot proceed


class Finding(BaseModel):
    code: str  # stable machine-readable code, goes into the audit trail
    severity: Severity
    message: str


# Illustrative Indian formats. Real systems keep these per country, as config.
ID_PATTERNS = {
    DocumentType.PASSPORT: re.compile(r"^[A-Z][0-9]{7}$"),
    DocumentType.NATIONAL_ID: re.compile(r"^[2-9][0-9]{11}$"),  # Aadhaar-style, 12 digits
    DocumentType.DRIVING_LICENSE: re.compile(r"^[A-Z]{2}[0-9]{2}[0-9]{4}[0-9]{7}$"),
}

# Mixed-case inside a word, e.g. "ANlTA": a typical OCR confusion (I/l/1, O/0)
NAME_NOISE = re.compile(r"[A-Z][a-z]+[A-Z]|[A-Z]{2,}[a-z]|[a-z][A-Z]")


def normalize_id(value: str) -> str:
    return re.sub(r"[\s\-]", "", value).upper()


def calculate_age(dob: date, today: date) -> int:
    years = today.year - dob.year
    if (today.month, today.day) < (dob.month, dob.day):
        years -= 1
    return years


def validate_identity(
    identity: ExtractedIdentity, today: date | None = None
) -> list[Finding]:
    today = today or date.today()  # injectable clock => testable
    findings: list[Finding] = []

    if identity.document_type == DocumentType.UNKNOWN:
        findings.append(Finding(code="DOC_TYPE_UNKNOWN", severity=Severity.REVIEW,
                                message="Could not determine document type"))

    if identity.expiry_date and identity.expiry_date < today:
        findings.append(Finding(code="DOC_EXPIRED", severity=Severity.HARD_FAIL,
                                message=f"Document expired on {identity.expiry_date}"))

    if identity.date_of_birth:
        dob = identity.date_of_birth
        if dob > today:
            findings.append(Finding(code="DOB_IN_FUTURE", severity=Severity.HARD_FAIL,
                                    message=f"Date of birth {dob} is in the future"))
        else:
            age = calculate_age(dob, today)
            if age < MIN_AGE:
                findings.append(Finding(code="UNDERAGE", severity=Severity.HARD_FAIL,
                                        message=f"Applicant is {age}, minimum is {MIN_AGE}"))
            elif age > MAX_PLAUSIBLE_AGE:
                findings.append(Finding(code="AGE_IMPLAUSIBLE", severity=Severity.REVIEW,
                                        message=f"Computed age {age} is implausible"))

    if identity.issue_date and identity.expiry_date and identity.issue_date >= identity.expiry_date:
        findings.append(Finding(code="DATES_INCONSISTENT", severity=Severity.REVIEW,
                                message="Issue date is not before expiry date"))

    if identity.id_number:
        pattern = ID_PATTERNS.get(identity.document_type)
        if pattern and not pattern.match(normalize_id(identity.id_number)):
            findings.append(Finding(code="ID_FORMAT", severity=Severity.REVIEW,
                                    message=f"ID number does not match {identity.document_type.value} format"))

    if identity.full_name:
        if NAME_NOISE.search(identity.full_name) or re.search(r"[0-9]", identity.full_name):
            findings.append(Finding(code="NAME_OCR_NOISE", severity=Severity.REVIEW,
                                    message="Name contains patterns typical of OCR errors"))

    return findings