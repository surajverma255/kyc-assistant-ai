"""Generate SYNTHETIC sample ID images for the demo (no real people, watermarked).

  uv run python scripts/make_sample_ids.py     (needs: uv add --dev pillow)
Output goes to src/kyc_agent/web/samples/. The PNGs are committed, so the deployed app
does not need Pillow or fonts.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "src" / "kyc_agent" / "web" / "samples"

SAMPLES = {
    "sample_passport_clean": ("PASSPORT", [
        ("Name", "RAHUL VERMA"), ("Date of Birth", "21-JUL-1988"), ("Document No", "K7654321"),
        ("Date of Issue", "01-JUL-2025"), ("Date of Expiry", "30-JUN-2045"), ("Nationality", "INDIAN")]),
    "sample_passport_expired": ("PASSPORT", [
        ("Name", "MEERA IYER"), ("Date of Birth", "09-FEB-1985"), ("Document No", "M2345678"),
        ("Date of Issue", "02-JAN-2010"), ("Date of Expiry", "01-JAN-2020"), ("Nationality", "INDIAN")]),
    "sample_passport_watchlist_name": ("PASSPORT", [
        ("Name", "VIKTOR MOROZOV"), ("Date of Birth", "02-MAY-1968"),
        ("Document No", "P1112223"), ("Date of Issue", "01-JUL-2025"),
        ("Date of Expiry", "30-JUN-2045"), ("Nationality", "INDIAN")]),
    "sample_driving_licence": ("DRIVING LICENCE", [
        ("Name", "PRIYA NAIR"), ("Date of Birth", "02-DEC-1994"), ("Document No", "MH1420110062821"),
        ("Date of Issue", "05-MAR-2022"), ("Date of Expiry", "04-MAR-2042")]),
}


def font(size, bold=False):
    for name in ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "arialbd.ttf" if bold else "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_spaced(d, xy, text, fnt, gap=50):
    """Draw word by word with a wide gap. OCR engines tend to glue words together when the
    gap is narrow, which is realistic noise but makes a poor first demo."""
    x, y = xy
    for word in text.split(" "):
        d.text((x, y), word, fill="black", font=fnt)
        x += d.textlength(word, font=fnt) + gap


def render(title, rows, path):
    img = Image.new("RGB", (1500, 160 + 110 * len(rows)), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1500, 110], fill="#1f3a8a")
    d.text((40, 28), f"REPUBLIC OF INDIA  {title}", fill="white", font=font(44, True))
    y = 140
    for label, value in rows:
        d.text((40, y), f"{label}:", fill="#555555", font=font(30))
        draw_spaced(d, (420, y - 4), value, font(38))
        y += 110
    d.text((40, img.height - 50), "SAMPLE - SYNTHETIC DATA - NOT A REAL DOCUMENT", fill="#b42318", font=font(26, True))
    img.save(path)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (title, rows) in SAMPLES.items():
        render(title, rows, OUT / f"{name}.png")
        print("wrote", name)
