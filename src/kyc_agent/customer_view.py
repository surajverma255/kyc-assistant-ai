"""What a CUSTOMER may be told. Deterministic, allow-list based.

Internal outcomes (sanctions hits, risk scores, enhanced review, compliance escalation)
must never reach the customer: telling someone they matched a watchlist can tip them off
and is often prohibited. So every internal status maps to a small set of fixed messages,
and several different internal outcomes deliberately share the SAME message.
"""
import re

UNDER_REVIEW = {
    "headline": "Your application is being reviewed",
    "detail": "Our team is reviewing your application. We will contact you if we need anything "
              "else from you. There is nothing more you need to do right now.",
    "can_reupload": False,
}

APPROVED = {
    "headline": "Your identity check is complete",
    "detail": "Thank you. Your identity verification is complete and your application can move "
              "to the next step.",
    "can_reupload": False,
}

NEEDS_NEW_DOCUMENT = {
    "headline": "Please upload a valid document",
    "detail": "The document you uploaded appears to be expired. Please upload a document that "
              "is currently valid.",
    "can_reupload": True,
}

UNABLE_TO_PROCEED = {
    "headline": "We can't continue this application online",
    "detail": "We are unable to complete this application automatically. A member of our team "
              "can help you with the next steps.",
    "can_reupload": False,
}

MORE_INFO = {
    "headline": "We may need a little more information",
    "detail": "Our team will get in touch with you about what is needed.",
    "can_reupload": False,
}

NOT_SUBMITTED = {
    "headline": "No application submitted yet",
    "detail": "Upload your document and share a few details so we can start verification.",
    "can_reupload": True,
}


def customer_status(status: str | None, finding_codes: set[str] | list[str] = ()) -> dict:
    codes = set(finding_codes)
    if status is None:
        return NOT_SUBMITTED
    if status in ("auto_approved", "approved_by_reviewer"):
        return APPROVED
    if status == "rejected":
        return NEEDS_NEW_DOCUMENT if "DOC_EXPIRED" in codes else UNABLE_TO_PROCEED
    if status == "rejected_by_reviewer":
        return UNABLE_TO_PROCEED
    if status == "awaiting_customer_info":
        return MORE_INFO
    # needs_review, needs_edd, escalated_compliance, pending_review, processing, error...
    # all look identical to the customer on purpose.
    return UNDER_REVIEW


# Words that belong to internal controls. Customers never see them, in tool output or in
# the assistant's own text. (PEP is NOT here: the form asks about it, which is legitimate.)
INTERNAL_TERMS = re.compile(
    r"sanction|watch\s?list|screening|risk\s+(?:score|rating|level)|high[- ]risk|"
    r"enhanced\s+due\s+diligence|\bedd\b|money\s+laundering|\baml\b|suspicious|"
    r"escalat\w*\s+to\s+compliance|compliance\s+(?:team|officer|review)|"
    r"\bSAR\b|tipping|adverse\s+media",
    re.I,
)


def leaks_internals(text: str) -> bool:
    return bool(INTERNAL_TERMS.search(text))
