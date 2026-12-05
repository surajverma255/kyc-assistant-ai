import sqlite3

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from kyc_agent.review import ReviewDecision
from kyc_agent.risk import ApplicationData, RiskAssessment, RiskFactor, RiskRating
from kyc_agent.explain import CaseSummary
from kyc_agent.rules import Finding, Severity
from kyc_agent.schemas import DocumentType, ExtractedIdentity
from kyc_agent.screening import HitStrength, ScreeningHit

# Every custom type that may be stored in a checkpoint. Anything not listed is
# treated as untrusted when a checkpoint is loaded.
CHECKPOINT_TYPES = [
    ApplicationData, ExtractedIdentity, Finding, ScreeningHit, RiskAssessment,
    RiskFactor, CaseSummary, ReviewDecision,
    DocumentType, Severity, HitStrength, RiskRating,
]


def make_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(
        allowed_msgpack_modules=[(t.__module__, t.__qualname__) for t in CHECKPOINT_TYPES]
    )


def make_checkpointer(db_path: str = "checkpoints.db") -> SqliteSaver:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    return SqliteSaver(conn, serde=make_serde())