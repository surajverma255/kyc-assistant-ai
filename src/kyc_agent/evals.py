"""Evaluation harness: a golden dataset plus scorers.

Two layers, because they fail in different ways:
  1. PIPELINE evals (deterministic, free, run in pytest/CI): given the extracted identity,
     does the real LangGraph workflow route every case to the right outcome?
  2. EXTRACTION evals (call the real LLM, run by hand): does the model read the document
     text correctly? Probabilistic, so scored as accuracy with a threshold.
"""
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver

from kyc_agent import graph as graph_module
from kyc_agent.explain import fallback_summary
from kyc_agent.schemas import ExtractedIdentity

GOLDEN_PATH = Path(__file__).resolve().parents[2] / "data" / "golden_cases.json"

# How strict an outcome is. Getting a LESS strict outcome than expected is a safety
# failure (we let something through); a MORE strict one is only an efficiency cost.
STRICTNESS = {"auto_approved": 0, "needs_review": 1, "needs_edd": 2,
              "escalated_compliance": 3, "rejected": 3}

EXTRACTION_FIELDS = ["document_type", "full_name", "date_of_birth", "id_number",
                     "issue_date", "expiry_date", "nationality"]


def load_cases(path: Path = GOLDEN_PATH) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ------------------------------------------------------------------ pipeline evals

@dataclass
class CaseResult:
    case_id: str
    expected: str
    actual: str
    codes_ok: bool = True
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.expected == self.actual and self.codes_ok

    @property
    def under_triaged(self) -> bool:
        """Safety failure: the system was LESS strict than it should have been."""
        return STRICTNESS[self.actual] < STRICTNESS[self.expected]


@dataclass
class PipelineReport:
    results: list[CaseResult] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return sum(r.passed for r in self.results) / len(self.results)

    @property
    def under_triaged(self) -> list[CaseResult]:
        return [r for r in self.results if r.under_triaged]

    @property
    def failures(self) -> list[CaseResult]:
        return [r for r in self.results if not r.passed]

    def gate_passed(self) -> bool:
        """Deterministic code must be perfect; any miss is a regression."""
        return not self.failures


def run_pipeline_case(case: dict, monkeypatch_target=graph_module) -> CaseResult:
    """Runs the REAL graph. Only the two LLM calls are stubbed: extraction returns the
    case's expected identity, and the summary uses the deterministic template."""
    identity = ExtractedIdentity.model_validate(case["expected_identity"])
    original = (monkeypatch_target.extract_identity, monkeypatch_target.summarize_case)
    monkeypatch_target.extract_identity = lambda _text: identity
    monkeypatch_target.summarize_case = lambda facts: (fallback_summary(facts), "fallback")
    try:
        compiled = monkeypatch_target.build_graph(MemorySaver())
        case_id = f"EVAL-{case['id']}-{uuid.uuid4().hex[:6]}"
        result = compiled.invoke(
            {"case_id": case_id, "ocr_text": case["ocr_text"],
             "application": monkeypatch_target.ApplicationData.model_validate(case["application"]),
             "audit_log": []},
            {"configurable": {"thread_id": case_id}},
        )
    finally:
        monkeypatch_target.extract_identity, monkeypatch_target.summarize_case = original
    codes = {f.code for f in result.get("findings", [])}
    wanted = set(case.get("expected_finding_codes", []))
    return CaseResult(case["id"], case["expected_status"], result["status"],
                      codes_ok=wanted <= codes,
                      detail=f"wanted codes {sorted(wanted)}, got {sorted(codes)}")


def run_pipeline_evals(cases: list[dict] | None = None) -> PipelineReport:
    return PipelineReport([run_pipeline_case(c) for c in (cases or load_cases())])


# ------------------------------------------------------------------ extraction evals

def _norm(value) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value)).strip().upper()


@dataclass
class ExtractionReport:
    per_field: dict[str, list[bool]] = field(default_factory=dict)
    misses: list[str] = field(default_factory=list)

    def field_accuracy(self, name: str) -> float:
        hits = self.per_field[name]
        return sum(hits) / len(hits)

    @property
    def overall(self) -> float:
        flat = [h for hits in self.per_field.values() for h in hits]
        return sum(flat) / len(flat)

    def gate_passed(self, overall_min: float = 0.95, id_min: float = 1.0) -> bool:
        # An ID number that is almost right is a wrong customer, so it must be exact.
        return self.overall >= overall_min and self.field_accuracy("id_number") >= id_min


def run_extraction_evals(extractor, cases: list[dict] | None = None) -> ExtractionReport:
    report = ExtractionReport(per_field={f: [] for f in EXTRACTION_FIELDS})
    for case in cases or load_cases():
        got = extractor(case["ocr_text"])
        want = ExtractedIdentity.model_validate(case["expected_identity"])
        for name in EXTRACTION_FIELDS:
            ok = _norm(getattr(got, name)) == _norm(getattr(want, name))
            report.per_field[name].append(ok)
            if not ok:
                report.misses.append(f"{case['id']}.{name}: wanted "
                                     f"{_norm(getattr(want, name))!r}, got {_norm(getattr(got, name))!r}")
    return report
