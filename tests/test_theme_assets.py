"""The customer page bundles its fonts (the strict CSP allows only same-origin assets)."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from kyc_agent.api.app import create_app
from kyc_agent.api.settings import ApiSettings

WEB = Path(__file__).resolve().parents[1] / "src" / "kyc_agent" / "web"


def test_every_font_in_css_exists_and_is_served(tmp_path):
    css = (WEB / "chat.css").read_text()
    paths = re.findall(r"url\((fonts/[^)]+)\)", css)
    assert paths, "expected bundled fonts"
    settings = ApiSettings(jwt_secret="x" * 40, app_db_path=str(tmp_path / "a.db"),
                           checkpoint_db_path=str(tmp_path / "c.db"), demo_mode=True)
    client = TestClient(create_app(settings))
    for rel in paths:
        assert (WEB / rel).is_file(), rel
        assert client.get(f"/ui/{rel}").status_code == 200, rel


def test_chat_page_has_no_external_assets_or_inline_styles():
    html = (WEB / "chat.html").read_text()
    assert "http://" not in html and "https://" not in html
    assert " style=" not in html and "<style" not in html
