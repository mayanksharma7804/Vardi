"""OCR for scanned PDF pages with the ``tesseract`` binary (Hindi + English). VM only.

No extra Python packages: pdfium renders the page to grayscale, it is handed to
tesseract as a PGM image on stdin, and the TSV output gives text plus word confidences.
Fields read from a page whose OCR confidence is low are not shown (abstention).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass, field

from vardi.extract.fields import Extraction, ExtractionResult

log = logging.getLogger("vardi.ocr")

OCR_DPI = 300
MIN_CONFIDENCE = 80.0  # mean word confidence (0-100) needed to show a field from the page
MAX_OCR_PAGES = 20  # per document: bounds CPU on a small VM
LOW_OCR_CAP = 0.5  # field confidence after a low-confidence OCR page (below the show threshold)


class OcrError(RuntimeError):
    pass


@dataclass(frozen=True)
class OcrText:
    text: str
    confidence: float  # mean word confidence 0-100; -1 when nothing was read


def page_to_pgm(page, dpi: int = OCR_DPI) -> bytes:
    bm = page.render(scale=dpi / 72, grayscale=True)
    if bm.n_channels != 1:
        raise OcrError(f"expected a grayscale bitmap, got {bm.n_channels} channels")
    w, h, stride = bm.width, bm.height, bm.stride
    buf = bytes(bm.buffer)
    rows = buf[: w * h] if stride == w else b"".join(buf[i * stride:i * stride + w] for i in range(h))
    return f"P5\n{w} {h}\n255\n".encode("ascii") + rows


def parse_tsv(tsv: str) -> OcrText:
    """Text (one line per OCR line) and mean word confidence from tesseract's TSV."""
    lines: dict[tuple[str, str, str], list[str]] = {}
    confs: list[float] = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue  # level 5 = word
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        if conf >= 0:
            confs.append(conf)
        lines.setdefault((cols[2], cols[3], cols[4]), []).append(cols[11].strip())  # block, par, line
    text = "\n".join(" ".join(words) for words in lines.values())
    return OcrText(text, sum(confs) / len(confs) if confs else -1.0)


def run_tesseract(image: bytes, *, binary: str = "tesseract", langs: str = "hin+eng",
                  timeout_s: int = 180) -> OcrText:
    try:
        proc = subprocess.run([binary, "stdin", "stdout", "-l", langs, "tsv"], input=image,
                              capture_output=True, timeout=timeout_s, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OcrError(str(e)) from e
    if proc.returncode != 0:
        raise OcrError(proc.stderr.decode("utf-8", errors="replace").strip()[:300])
    return parse_tsv(proc.stdout.decode("utf-8", errors="replace"))


@dataclass
class TesseractOcr:
    """Pass as ``extract_text(..., ocr_page=...)``; one instance per document."""

    binary: str
    langs: str = "hin+eng"
    max_pages: int = MAX_OCR_PAGES
    confidence: dict[int, float] = field(default_factory=dict)  # page number -> mean confidence

    def __call__(self, page, number: int) -> str:
        if len(self.confidence) >= self.max_pages:
            self.confidence[number] = -1.0
            return ""
        try:
            res = run_tesseract(page_to_pgm(page), binary=self.binary, langs=self.langs)
        except OcrError as e:  # one bad page must not lose the rest of the document
            log.warning("OCR failed on page %d: %s", number, e)
            self.confidence[number] = -1.0
            return ""
        self.confidence[number] = res.confidence
        return res.text


def make_ocr(binary: str | None = None) -> TesseractOcr | None:
    """An OCR engine if tesseract is installed, else None (scanned pages stay unread)."""
    path = binary or shutil.which("tesseract")
    return TesseractOcr(path) if path else None


def cap_low_confidence(result: ExtractionResult, confidence: dict[int, float],
                       minimum: float = MIN_CONFIDENCE) -> list[str]:
    """Hide fields that came from a page OCR could not read well. Returns the fields hidden."""
    hidden = []
    for name, e in list(result.fields.items()):
        conf = confidence.get(e.page)
        if conf is not None and conf < minimum and e.confidence > LOW_OCR_CAP:
            result.fields[name] = Extraction(e.field, e.value, e.page, e.snippet, LOW_OCR_CAP, e.method,
                                             e.notes + (f"page {e.page} read by OCR, confidence {conf:.0f}",))
            result.warnings.append(f"{name}: low OCR confidence on page {e.page}")
            hidden.append(name)
    return hidden
