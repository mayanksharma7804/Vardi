import asyncio
from datetime import date

import pytest
import respx
from pdfgen import make_pdf

from vardi.docs.store import NotAPdf, download_pdf, sha256_bytes, store_pdf
from vardi.docs.text import extract_text
from vardi.extract.fields import extract_fields
from vardi.fetch.client import PoliteFetcher

NOTICE = make_pdf([
    [
        "INDIAN AIR FORCE - AFCAT 01/2027 (test document)",
        "Online registration will open on 01 Dec 2026.",
        "Online registration will close on 30 Dec 2026 (2359 hrs).",
        "Date of examination: 14 Feb 2027.",
    ],
    [],  # an empty page behaves like a scanned page (no text layer)
    [
        "Flying Branch: born not earlier than 02 Jan 2004 and not later than 01 Jan 2008.",
        "Examination fee of Rs. 550 + GST.",
    ],
])


async def _nosleep(_s):
    return None


def test_store_is_content_addressed_and_idempotent(tmp_path):
    a = store_pdf(NOTICE, "https://x.gov.in/a.pdf", docs_dir=tmp_path)
    b = store_pdf(NOTICE, "https://x.gov.in/copy.pdf", docs_dir=tmp_path)
    assert a.sha256 == b.sha256 == sha256_bytes(NOTICE)
    assert a.path.name == f"{a.sha256}.pdf" and len(list(tmp_path.iterdir())) == 1


def test_rejects_html_error_page_disguised_as_pdf(tmp_path):
    with pytest.raises(NotAPdf):
        store_pdf(b"<html>404 not found</html>", "https://x.gov.in/a.pdf", docs_dir=tmp_path)


def test_text_extraction_flags_scanned_pages(tmp_path):
    doc = extract_text(store_pdf(NOTICE, "u", docs_dir=tmp_path).path)
    assert len(doc.pages) == 3
    assert "registration will close on 30 Dec 2026" in doc.pages[0].text
    assert doc.pages[0].lang == "en"
    assert doc.scanned_pages == [2]


def test_ocr_hook_used_only_for_scanned_pages():
    calls = []

    def fake_ocr(_page, number):
        calls.append(number)
        return "OCR TEXT"

    doc = extract_text(NOTICE, ocr_page=fake_ocr)
    assert calls == [2] and doc.pages[1].ocr_used and doc.scanned_pages == []


def test_pdf_to_fields_end_to_end(tmp_path):
    doc = extract_text(NOTICE)
    res = extract_fields(doc.texts())
    shown = res.shown_fields()
    assert shown["apply_end"].value == date(2026, 12, 30) and shown["apply_end"].page == 1
    assert shown["dob_window"].value == (date(2004, 1, 2), date(2008, 1, 1))
    assert shown["dob_window"].page == 3
    assert shown["fee"].value == 550


@respx.mock
def test_download_pdf(tmp_path):
    respx.get("https://x.gov.in/robots.txt").respond(404)
    respx.get("https://x.gov.in/n.pdf").respond(200, content=NOTICE,
                                                headers={"Last-Modified": "Tue, 01 Dec 2026 10:00:00 GMT"})

    async def go():
        async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
            return await download_pdf(f, "https://x.gov.in/n.pdf", docs_dir=tmp_path)

    doc = asyncio.run(go())
    assert doc.path.exists() and doc.last_modified.startswith("Tue")
