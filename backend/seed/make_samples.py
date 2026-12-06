"""Builds synthetic CV files and their extraction fixtures. Run once; outputs are committed.

    python -m seed.make_samples

- seed/samples/cvs/<key>.pdf (or .docx): the CV files (seeded accounts upload these; two are for the live demo)
- seed/fixtures/cv/<sha256 of normalised text>.json: the hand-checked extraction used in AI_PROVIDER=fixture
- seed/samples/cvs/unknown-cv.pdf: a CV with no fixture, to show the honest keyword fallback"""
import io
import json
from pathlib import Path

import docx
import pymupdf

from app.integrations.ai.fixture_provider import FIXTURE_DIR, text_key
from app.integrations.ai.schemas import CvExtractionOutput
from app.modules.experts.cv import DOCX, PDF, _norm, extract_text
from seed.personas import PERSONAS, cv_text, extraction

SAMPLES = Path(__file__).resolve().parent / "samples" / "cvs"

UNKNOWN = """Jordan Reyes
Product Analyst
jordan.reyes@example.com | Spain

Product analyst with SQL and Python experience in mobile gaming.
Built Excel and SQL dashboards for monetisation; some machine learning prototypes in Python."""


def pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    left = page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=10, fontname="helv")
    if left < 0:
        raise ValueError("CV text overflowed the page")
    return doc.tobytes(deflate=True, garbage=3)


def docx_bytes(text: str) -> bytes:
    d = docx.Document()
    for line in text.split("\n"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for old in FIXTURE_DIR.glob("*.json"):
        old.unlink()
    for p in PERSONAS:
        text = cv_text(p)
        fmt = p.get("fmt", "pdf")
        data = docx_bytes(text) if fmt == "docx" else pdf_bytes(text)
        extracted = extract_text(data, DOCX if fmt == "docx" else PDF)
        norm = _norm(extracted)
        for label, ev in p["skills"] + p["domains"]:
            assert _norm(ev) in norm, f"{p['key']}: evidence for {label!r} not in CV text"
        fixture = extraction(p)
        CvExtractionOutput.model_validate(fixture)
        (FIXTURE_DIR / f"{text_key(extracted)}.json").write_text(json.dumps(fixture, indent=2) + "\n")
        (SAMPLES / p.get("sample", f"{p['key']}.{fmt}")).write_bytes(data)
    (SAMPLES / "unknown-cv.pdf").write_bytes(pdf_bytes(UNKNOWN))
    print(f"Wrote {len(PERSONAS)} CVs + fixtures, and unknown-cv.pdf")


if __name__ == "__main__":
    main()
