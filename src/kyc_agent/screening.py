import csv
import re
import unicodedata
from datetime import date
from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel
from rapidfuzz import fuzz

from kyc_agent.schemas import ExtractedIdentity

WATCHLIST_PATH = Path(__file__).resolve().parents[2] / "data" / "watchlist.csv"

# Tunable. In production these are set with compliance, measured on labelled data.
POSSIBLE_THRESHOLD = 85.0
STRONG_THRESHOLD = 90.0


class WatchlistEntry(BaseModel):
    entry_id: str
    name: str
    aliases: list[str] = []
    dob: str | None = None  # "YYYY", "YYYY-MM" or "YYYY-MM-DD"
    list_source: str


class HitStrength(str, Enum):
    CONFIRMED_CANDIDATE = "confirmed_candidate"  # escalate to compliance
    POTENTIAL = "potential"                      # human review
    DISCOUNTED = "discounted"                    # logged, not routed


class ScreeningHit(BaseModel):
    entry_id: str
    list_source: str
    matched_on: str
    score: float
    dob_match: bool | None  # None = cannot compare
    strength: HitStrength
    reason: str


def normalize_name(name: str) -> str:
    """Uppercase, strip accents and punctuation, collapse whitespace."""
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = re.sub(r"[^\w\s]", " ", name)
    return " ".join(name.upper().split())


def load_watchlist(path: Path = WATCHLIST_PATH) -> list[WatchlistEntry]:
    entries = []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            entries.append(
                WatchlistEntry(
                    entry_id=row["entry_id"],
                    name=row["name"],
                    aliases=[a for a in row["aliases"].split("|") if a],
                    dob=row["dob"] or None,
                    list_source=row["list_source"],
                )
            )
    return entries


@lru_cache(maxsize=1)
def get_watchlist() -> tuple[WatchlistEntry, ...]:
    return tuple(load_watchlist())


def dob_matches(customer_dob: date | None, listed_dob: str | None) -> bool | None:
    if customer_dob is None or listed_dob is None:
        return None
    # Handles partial dates: "1972" matches any date in 1972
    return customer_dob.isoformat().startswith(listed_dob)


def classify(score: float, dob_match: bool | None) -> tuple[HitStrength, str] | None:
    if score < POSSIBLE_THRESHOLD:
        return None
    if dob_match is False:
        return HitStrength.DISCOUNTED, "name similar but date of birth contradicts"
    if dob_match is True and score >= STRONG_THRESHOLD:
        return HitStrength.CONFIRMED_CANDIDATE, "strong name match and date of birth agrees"
    return HitStrength.POTENTIAL, "name similar; date of birth not conclusive"


def screen_identity(
    identity: ExtractedIdentity, watchlist
) -> list[ScreeningHit]:
    if not identity.full_name:
        return []
    query = normalize_name(identity.full_name)
    hits: list[ScreeningHit] = []

    for entry in watchlist:
        best_score, best_name = 0.0, ""
        for candidate in [entry.name, *entry.aliases]:
            score = fuzz.token_sort_ratio(query, normalize_name(candidate))
            if score > best_score:
                best_score, best_name = score, candidate

        verdict = classify(best_score, dob_matches(identity.date_of_birth, entry.dob))
        if verdict:
            strength, reason = verdict
            hits.append(
                ScreeningHit(
                    entry_id=entry.entry_id,
                    list_source=entry.list_source,
                    matched_on=best_name,
                    score=round(best_score, 1),
                    dob_match=dob_matches(identity.date_of_birth, entry.dob),
                    strength=strength,
                    reason=reason,
                )
            )
    return sorted(hits, key=lambda h: h.score, reverse=True)