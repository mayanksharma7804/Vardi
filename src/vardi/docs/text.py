"""Per-page text from PDFs, with scanned-page detection.

OCR (Tesseract, hin+eng) runs on the VM only and only for pages flagged as scanned;
it plugs in through ``ocr_page`` (see ``vardi.docs.ocr``, enabled with VARDI_OCR=1).
Locally, scanned pages are reported, not OCR'd.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

MIN_CHARS_FOR_TEXT_PAGE = 40
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_LATIN = re.compile(r"[A-Za-z]")


@dataclass
class PageText:
    number: int  # 1-based
    text: str
    scanned: bool
    ocr_used: bool = False
    lang: str = "en"  # en | hi | mixed | none


@dataclass
class DocText:
    pages: list[PageText] = field(default_factory=list)

    @property
    def scanned_pages(self) -> list[int]:
        return [p.number for p in self.pages if p.scanned and not p.ocr_used]

    def texts(self) -> list[str]:
        return [p.text for p in self.pages]


def _lang(text: str) -> str:
    hi, en = len(_DEVANAGARI.findall(text)), len(_LATIN.findall(text))
    if not hi and not en:
        return "none"
    if hi > 3 * en:
        return "hi"
    if en > 3 * hi:
        return "en"
    return "mixed"


def extract_text(path: Path | bytes, *, ocr_page: Callable[[object, int], str] | None = None,
                 max_pages: int = 200) -> DocText:
    pdf = pdfium.PdfDocument(path)
    try:
        doc = DocText()
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            try:
                tp = page.get_textpage()
                try:
                    text = tp.get_text_bounded()
                finally:
                    tp.close()
                text = text.replace("\r\n", "\n").replace("\r", "\n")
                scanned = len(text.strip()) < MIN_CHARS_FOR_TEXT_PAGE
                pt = PageText(i + 1, text, scanned)
                if scanned and ocr_page is not None:
                    pt.text, pt.ocr_used = ocr_page(page, i + 1), True
                pt.lang = _lang(pt.text)
                doc.pages.append(pt)
            finally:
                page.close()
        return doc
    finally:
        pdf.close()
