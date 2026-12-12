"""OCR plumbing. Tesseract itself is not run here (VM only): its output is faked."""

import subprocess
from datetime import date

import pytest
from pdfgen import make_pdf

from vardi.docs import ocr
from vardi.docs.ocr import (
    LOW_OCR_CAP,
    OcrError,
    OcrText,
    TesseractOcr,
    cap_low_confidence,
    make_ocr,
    page_to_pgm,
    parse_tsv,
    run_tesseract,
)
from vardi.docs.text import extract_text
from vardi.extract.fields import SHOW_THRESHOLD, extract_fields

TSV = "\n".join([
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
    "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t",
    "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t96.5\tLast",
    "5\t1\t1\t1\t1\t2\t0\t0\t10\t10\t93.5\tdate:",
    "5\t1\t1\t1\t1\t3\t0\t0\t10\t10\t90\t30.12.2026",
    "5\t1\t1\t1\t2\t1\t0\t0\t10\t10\t80\tअंतिम",
    "5\t1\t1\t1\t2\t2\t0\t0\t10\t10\t-1\t ",
])


def test_parse_tsv_groups_lines_and_averages_confidence():
    res = parse_tsv(TSV)
    assert res.text == "Last date: 30.12.2026\nअंतिम"
    assert res.confidence == pytest.approx((96.5 + 93.5 + 90 + 80) / 4)
    assert parse_tsv("header only") == OcrText("", -1.0)


def test_page_to_pgm_real_page():
    import pypdfium2 as pdfium

    page = pdfium.PdfDocument(make_pdf([["Hello"]]))[0]
    pgm = page_to_pgm(page, dpi=36)
    header, _, body = pgm.partition(b"\n255\n")
    w, h = map(int, header.split(b"\n")[1].split())
    assert header.startswith(b"P5") and len(body) == w * h


class _Bitmap:
    def __init__(self, width, height, stride, buffer, n_channels=1):
        self.width, self.height, self.stride, self.buffer, self.n_channels = width, height, stride, buffer, n_channels


class _Page:
    def __init__(self, bitmap):
        self.bitmap = bitmap

    def render(self, **_):
        return self.bitmap


def test_page_to_pgm_strips_row_padding():
    assert page_to_pgm(_Page(_Bitmap(3, 2, 4, b"abcXdefY"))) == b"P5\n3 2\n255\nabcdef"
    with pytest.raises(OcrError):
        page_to_pgm(_Page(_Bitmap(1, 1, 3, b"rgb", n_channels=3)))


def test_run_tesseract(monkeypatch):
    calls = []

    def fake_run(args, **kw):
        calls.append((args, kw["input"]))
        return subprocess.CompletedProcess(args, 0, TSV.encode("utf-8"), b"")

    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    assert run_tesseract(b"P5...", binary="/usr/bin/tesseract").text.startswith("Last date")
    assert calls[0] == (["/usr/bin/tesseract", "stdin", "stdout", "-l", "hin+eng", "tsv"], b"P5...")

    monkeypatch.setattr(ocr.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 1, b"", b"Failed loading language 'hin'"))
    with pytest.raises(OcrError, match="hin"):
        run_tesseract(b"x")


def test_run_tesseract_missing_binary(tmp_path):
    with pytest.raises(OcrError):
        run_tesseract(b"x", binary=str(tmp_path / "no-tesseract"))


def test_engine_page_limit_and_failures(monkeypatch):
    results = iter([OcrText("one", 90.0), OcrError("boom")])

    def fake(image, **kw):
        r = next(results)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(ocr, "run_tesseract", fake)
    monkeypatch.setattr(ocr, "page_to_pgm", lambda page: b"img")
    engine = TesseractOcr("tesseract", max_pages=2)
    assert engine(None, 1) == "one"
    assert engine(None, 2) == ""  # failed page: empty, the rest goes on
    assert engine(None, 3) == ""  # over the limit: not attempted
    assert engine.confidence == {1: 90.0, 2: -1.0, 3: -1.0}


def test_make_ocr(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: None)
    assert make_ocr() is None
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    assert make_ocr().binary == "/usr/bin/tesseract"


def test_scanned_page_is_read_and_low_confidence_fields_hidden(monkeypatch):
    pdf = make_pdf([["Online registration will open on 01 Dec 2026."], []])  # page 2 is "scanned"
    monkeypatch.setattr(ocr, "page_to_pgm", lambda page: b"img")
    monkeypatch.setattr(ocr, "run_tesseract", lambda image, **kw: OcrText("Last date: 30.12.2026", 62.0))
    engine = TesseractOcr("tesseract")
    text = extract_text(pdf, ocr_page=engine)
    assert text.pages[1].ocr_used and engine.confidence == {2: 62.0}
    res = extract_fields(text.texts())
    assert res.fields["apply_end"].value == date(2026, 12, 30)
    assert cap_low_confidence(res, engine.confidence) == ["apply_end"]
    assert res.fields["apply_end"].confidence == LOW_OCR_CAP < SHOW_THRESHOLD
    assert "read by OCR, confidence 62" in res.fields["apply_end"].notes[-1]
    assert set(res.shown_fields()) == {"apply_start"}  # page 1 had real text
    assert cap_low_confidence(res, {2: 95.0}) == []
