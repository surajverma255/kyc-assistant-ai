from enum import Enum
from typing import Literal

from pydantic import BaseModel


class ApplicationData(BaseModel):
    """What the customer declared on the application form."""

    country_of_residence: str  # ISO 3166-1 alpha-2
    occupation_category: Literal[
        "salaried", "self_employed", "cash_intensive_business", "student", "retired", "other"
    ]
    declared_pep: bool = False
    source_of_funds_provided: bool = True
    expected_monthly_volume_inr: int
    channel: Literal["in_branch", "digital_remote"]


class RiskRating(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RiskFactor(BaseModel):
    name: str
    points: int
    detail: str


class RiskAssessment(BaseModel):
    score: int
    rating: RiskRating
    factors: list[RiskFactor]
    edd_required: bool


# ILLUSTRATIVE ONLY. XA/XB are ISO "user-assigned" codes, i.e. fictional countries.
# A real deployment loads the institution's approved country-risk list.
COUNTRY_RISK: dict[str, tuple[str, int]] = {
    "XA": ("high", 30),
    "XB": ("medium", 15),
}

MEDIUM_THRESHOLD = 30
HIGH_THRESHOLD = 60


def assess_risk(app: ApplicationData) -> RiskAssessment:
    factors: list[RiskFactor] = []

    tier = COUNTRY_RISK.get(app.country_of_residence.upper())
    if tier:
        factors.append(RiskFactor(
            name="country_risk", points=tier[1],
            detail=f"Residence country code {app.country_of_residence.upper()} is in the {tier[0]} tier"))

    if app.occupation_category == "cash_intensive_business":
        factors.append(RiskFactor(name="occupation", points=15,
                                  detail="Cash-intensive business"))

    if app.declared_pep:
        factors.append(RiskFactor(name="declared_pep", points=35,
                                  detail="Customer declared politically exposed person status"))

    if app.expected_monthly_volume_inr > 1_000_000:
        factors.append(RiskFactor(name="expected_volume", points=25,
                                  detail="Expected monthly volume above 1,000,000 INR"))
    elif app.expected_monthly_volume_inr > 100_000:
        factors.append(RiskFactor(name="expected_volume", points=10,
                                  detail="Expected monthly volume above 100,000 INR"))

    if app.channel == "digital_remote":
        factors.append(RiskFactor(name="channel", points=10,
                                  detail="Non-face-to-face onboarding"))

    if not app.source_of_funds_provided:
        factors.append(RiskFactor(name="source_of_funds", points=15,
                                  detail="Source of funds not provided"))

    score = min(100, sum(f.points for f in factors))
    if score >= HIGH_THRESHOLD:
        rating = RiskRating.HIGH
    elif score >= MEDIUM_THRESHOLD:
        rating = RiskRating.MEDIUM
    else:
        rating = RiskRating.LOW

    # Knock-out rule: policy override that ignores the score
    edd_required = app.declared_pep or rating == RiskRating.HIGH

    return RiskAssessment(score=score, rating=rating, factors=factors, edd_required=edd_required)