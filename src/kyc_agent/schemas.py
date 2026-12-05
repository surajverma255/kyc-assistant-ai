from datetime import date
from enum import Enum
from pydantic import BaseModel, Field


class DocumentType(str, Enum):
    PASSPORT = "passport"
    NATIONAL_ID = "national_id"
    DRIVING_LICENSE = "driving_license"
    UNKNOWN = "unknown"


class ExtractedIdentity(BaseModel):
    """Fields extracted from an identity document. null = not present/unreadable."""

    document_type: DocumentType = Field(
        description="Type of document; 'unknown' if unclear"
    )
    full_name: str | None = Field(None, description="Full name exactly as printed")
    date_of_birth: date | None = Field(None, description="YYYY-MM-DD")
    id_number: str | None = Field(None, description="Document/ID number exactly as printed")
    issue_date: date | None = Field(None, description="YYYY-MM-DD")
    expiry_date: date | None = Field(None, description="YYYY-MM-DD")
    nationality: str | None = Field(None, description="As printed on the document")

    def missing_fields(self) -> list[str]:
        """Deterministic check, computed in code, not by the LLM."""
        required = ["full_name", "date_of_birth", "id_number", "expiry_date"]
        return [f for f in required if getattr(self, f) is None]