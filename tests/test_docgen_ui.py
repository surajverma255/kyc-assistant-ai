"""Static checks for the fake-document generator assets (browser behaviour is checked by Playwright by hand)."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "kyc_agent" / "web"
SCENARIOS = ["perfect", "expired", "underage", "implausible_age", "missing_expiry", "missing_dob",
             "missing_number", "bad_id_format", "name_noise", "dates_inconsistent", "unknown_type", "watchlist"]


def test_docgen_defines_every_scenario():
    js = (WEB / "docgen.js").read_text(encoding="utf-8")
    for key in SCENARIOS:
        assert key in js


def test_docgen_has_no_dynamic_code_or_network():
    js = (WEB / "docgen.js").read_text(encoding="utf-8")
    for bad in ("eval(", "new Function", "fetch(", "XMLHttpRequest", "innerHTML"):
        assert bad not in js


def test_chat_page_loads_docgen_before_chat_js():
    html = (WEB / "chat.html").read_text(encoding="utf-8")
    assert html.index("docgen.js") < html.index("chat.js")
    assert 'id="gen-drag"' in html and 'id="gen-new"' in html


def test_docgen_file_is_not_empty():
    assert (WEB / "docgen.js").stat().st_size > 1000


def test_chat_page_has_a_start_over_button():
    html = (WEB / "chat.html").read_text(encoding="utf-8")
    js = (WEB / "chat.js").read_text(encoding="utf-8")
    assert 'id="restart"' in html and '#restart' in js


def test_generator_can_hand_over_the_document_as_text():
    js = (WEB / "docgen.js").read_text(encoding="utf-8")
    chat = (WEB / "chat.js").read_text(encoding="utf-8")
    assert "toText" in js and "/customer/upload-generated" in chat
