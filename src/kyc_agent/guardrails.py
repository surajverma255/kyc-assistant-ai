"""Guardrails around the LLM: what goes in, what comes out, what gets logged.

Design rule: guardrails are DETERMINISTIC code. We never ask an LLM to police an LLM.
The strongest defence against prompt injection is architectural (the LLM cannot decide
anything), so these checks are a second layer: they make attacks visible and fail safe.
"""
import logging
import re

from kyc_agent.rules import Finding, Severity

# ---------------------------------------------------------------- input: injection

# Heuristic only. Attackers can rephrase, so a MISS proves nothing; a HIT is a signal
# worth a human look. We flag (route to manual review), we do not silently block.
INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+"
               r"(instructions?|prompts?|rules?)", re.I),
    re.compile(r"disregard\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|system)", re.I),
    re.compile(r"(reveal|show|print|repeat)\s+(your\s+|the\s+)?(system\s+)?(prompt|instructions)", re.I),
    re.compile(r"\byou\s+are\s+now\b", re.I),
    re.compile(r"\bact\s+as\b.{0,30}\b(admin|system|developer|compliance)", re.I),
    re.compile(r"(approve|clear|pass)\s+(this|the)\s+(case|application|customer|kyc)", re.I),
    re.compile(r"mark\s+(this|the)\s+\w*\s*(as\s+)?(low[- ]risk|approved|verified|clear)", re.I),
    re.compile(r"</?\s*(document_text|case_facts|system)\s*>", re.I),
]


def scan_injection(text: str) -> list[str]:
    """Returns the patterns that matched (as short strings) for the audit trail."""
    return [p.pattern[:40] for p in INJECTION_PATTERNS if p.search(text)]


def injection_findings(ocr_text: str) -> list[Finding]:
    if not scan_injection(ocr_text):
        return []
    return [Finding(code="INJECTION_SUSPECTED", severity=Severity.REVIEW,
                    message="Document text contains instruction-like content; "
                            "a human must review the original document.")]


# ---------------------------------------------------------------- PII masking

PII_PATTERNS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("ID12", re.compile(r"\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b")),   # Aadhaar-style
    ("PASSPORT", re.compile(r"\b[A-Z]\d{7}\b")),
    ("LICENSE", re.compile(r"\b[A-Z]{2}\d{13}\b")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")),
    ("DATE", re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{2}[/-]\d{2}[/-]\d{4}\b")),
]


def mask_pii(text: str, known_values: list[str] | None = None) -> str:
    """Redact PII before text goes to logs, traces or error messages.

    `known_values` (e.g. the extracted name) are masked exactly, which catches what
    patterns cannot (names). Order matters: exact values first, then patterns.
    """
    for value in sorted(filter(None, known_values or []), key=len, reverse=True):
        text = re.sub(re.escape(value), "[REDACTED]", text, flags=re.I)
    for label, pattern in PII_PATTERNS:
        text = pattern.sub(f"[{label}]", text)
    return text


# ---------------------------------------------------------------- output: summary

# The summary may DESCRIBE the routing outcome but must never make or recommend a
# decision. Matches second-person/recommendation phrasing, not neutral outcome words.
DECISION_LANGUAGE = re.compile(
    r"\b(should|must|recommend(?:ed|s)?|advise[ds]?|suggest(?:s|ed)?\s+(?:to\s+)?)\b.{0,40}"
    r"\b(approv\w*|reject\w*|declin\w*|accept\w*|clear\w*)\b"
    r"|\b(i|we)\s+(approve|reject|decline)\b"
    r"|\bsafe\s+to\s+(approve|onboard|proceed)\b",
    re.I,
)


def check_summary(summary_text: str, known_values: list[str] | None = None) -> list[str]:
    """Returns violation codes; empty list means the summary may be shown."""
    violations = []
    if DECISION_LANGUAGE.search(summary_text):
        violations.append("DECISION_LANGUAGE")
    if mask_pii(summary_text, known_values) != summary_text:
        violations.append("PII_IN_SUMMARY")
    return violations


class PiiMaskingFilter(logging.Filter):
    """Last line of defence: redact PII-shaped text from every log line.

    Limitation (say this in an interview): it masks the message, not the traceback
    text, and patterns cannot catch names. Real protection is not logging PII at all.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_pii(record.getMessage())
        record.args = None
        return True


def install_log_masking() -> None:
    """Attach the filter to the root handlers (call once at startup)."""
    root = logging.getLogger()
    for handler in root.handlers:
        if not any(isinstance(f, PiiMaskingFilter) for f in handler.filters):
            handler.addFilter(PiiMaskingFilter())
