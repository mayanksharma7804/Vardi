"""Read result / merit lists from PDF *tables* (pdfplumber), mapping columns by header.

The line-based reader in ``rows.py`` assumes ``S.No  Roll  Name  [numbers]`` on one line.
Real lists break that: names wrap inside a cell, columns come in another order
(Name before Roll), or there are extra columns (Father's name, Category). When the PDF
has a ruled table, reading the cells and mapping each column by its header
(English or Hindi) is more reliable.

- A header row needs a roll-number column plus one more known column.
- Tables on later pages without a header reuse the last header if the column count
  matches (the usual "continued" page).
- Date-of-birth columns are dropped: their cells are counted, never stored.
- Unknown columns (father's name, category, gender, ...) are ignored.

The result goes through the same validators as the text reader; ``best_result`` picks
whichever reading is better, so a PDF without tables loses nothing.
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from vardi.lists.rows import (
    ROLL_DEFAULT,
    ListResult,
    Row,
    _validate,
    extract_roll_only,
    extract_rows,
    find_stated_total,
)

log = logging.getLogger(__name__)

MAX_TABLE_PAGES = 80

# Header synonyms, English and Hindi. The longest synonym found in a cell wins, so
# "Father's Name" maps to the ignored ``father`` column, not to ``name``.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "serial": ("s no", "sno", "sl no", "slno", "sr no", "srno", "serial no", "serial",
               "s n", "क्रम सं", "क्रम संख्या", "क्र सं", "क्रमांक"),
    "roll": ("roll no", "roll number", "rollno", "roll", "registration no", "regn no",
             "अनुक्रमांक", "रोल नं", "रोल नंबर", "रोल संख्या"),
    "name": ("name", "candidate name", "name of candidate", "name of the candidate",
             "नाम", "उम्मीदवार का नाम", "अभ्यर्थी का नाम"),
    "rank": ("rank", "merit", "order of merit", "merit no", "merit position", "air",
             "रैंक", "योग्यता क्रम", "मेरिट"),
    "written": ("written", "written marks", "written test", "written exam", "लिखित"),
    "ssb": ("ssb", "ssb marks", "interview", "personality test", "साक्षात्कार"),
    "total": ("total", "total marks", "final marks", "aggregate", "कुल", "कुल अंक"),
    "dob": ("dob", "date of birth", "d o b", "birth date", "जन्म तिथि", "जन्म तारीख"),
    "father": ("father", "fathers name", "father s name", "पिता", "पिता का नाम"),
}
NUMBER_FIELDS = ("rank", "written", "ssb", "total")


def _norm(cell: str | None) -> str:
    s = unicodedata.normalize("NFKC", cell or "").lower()
    s = re.sub(r"[.,:;/()\[\]'’`_\-]+", " ", s)
    return " ".join(s.split())


def classify_header(cell: str | None) -> str | None:
    """The field a header cell names, or None. Whole-word match; longest synonym wins."""
    text = f" {_norm(cell)} "
    best, best_len = None, 0
    for fld, syns in SYNONYMS.items():
        for syn in syns:
            if f" {syn} " in text and len(syn) > best_len:
                best, best_len = fld, len(syn)
    return best


def map_columns(header: list[str | None]) -> dict[str, int] | None:
    """Field -> column index for a header row; None if it is not a list header."""
    cols: dict[str, int] = {}
    for i, cell in enumerate(header):
        fld = classify_header(cell)
        if fld and fld not in cols:
            cols[fld] = i
    known = {k for k in cols if k not in ("father",)}
    if "roll" not in cols or len(known) < 2:
        return None
    return cols


@dataclass(frozen=True)
class PageTable:
    page: int  # 1-based
    rows: list[list[str | None]]


def _cell(row: list[str | None], i: int | None) -> str:
    if i is None or i >= len(row):
        return ""
    return " ".join((row[i] or "").split())


_NUM = re.compile(r"^\d+(?:\.\d+)?$")


def rows_from_tables(tables: list[PageTable], *, roll_pattern: str = ROLL_DEFAULT,
                     heading_text: str = "") -> ListResult:
    roll_rx = re.compile(rf"^(?:{roll_pattern})$")
    rows: list[Row] = []
    dropped = 0
    cols: dict[str, int] | None = None
    width = 0
    for t in tables:
        body = t.rows
        # A header may be the first or second row (a title row can sit above it).
        for h in range(min(2, len(body))):
            found = map_columns(body[h])
            if found:
                cols, width, body = found, len(body[h]), body[h + 1:]
                break
        else:
            if cols is None or not body or len(body[0]) != width:
                continue  # not a list table, or not a continuation of one
        for lno, r in enumerate(body, start=1):
            roll = _cell(r, cols.get("roll")).replace(" ", "").upper()
            if not roll_rx.match(roll):
                continue  # a sub-heading, a repeated header, or an empty row
            name = _cell(r, cols.get("name")).replace("’", "'").replace("`", "'").strip(" .-")
            if "name" in cols and not re.search(r"[^\W\d_]", name):
                continue
            if _cell(r, cols.get("dob")):
                dropped += 1  # counted, never stored
            serial_txt = _cell(r, cols.get("serial")).rstrip(".)")
            nums: list[float] = []
            for fld in sorted((f for f in NUMBER_FIELDS if f in cols), key=cols.get):
                v = _cell(r, cols[fld])
                if _NUM.match(v):
                    nums.append(float(v))
            rows.append(Row(int(serial_txt) if serial_txt.isdigit() else None, roll,
                            name.upper(), tuple(nums), t.page, lno))
    res = ListResult(rows, find_stated_total(heading_text) if heading_text else None,
                     dob_dropped=dropped)
    _validate(res)
    return res


def extract_tables(source: Path | bytes, *, max_pages: int = MAX_TABLE_PAGES) -> list[PageTable]:
    """Ruled tables per page. Empty if pdfplumber is missing or the PDF cannot be read."""
    try:
        import pdfplumber
    except ImportError:  # optional at runtime: the text reader still works
        return []
    out: list[PageTable] = []
    try:
        fh = io.BytesIO(source) if isinstance(source, bytes) else source
        with pdfplumber.open(fh) as pdf:
            for pno, page in enumerate(pdf.pages[:max_pages], start=1):
                for rows in page.extract_tables():
                    if rows:
                        out.append(PageTable(pno, rows))
                page.flush_cache()
    except Exception as exc:  # a malformed PDF must not stop the text reader
        log.warning("table extraction failed: %s: %s", type(exc).__name__, exc)
        return []
    return out


def best_result(text_res: ListResult, table_res: ListResult | None) -> ListResult:
    """The better of two readings: a clean one beats a partial one, then more rows wins.

    The stated total comes from the page text, so the table reading borrows it when it
    has none of its own (and is re-validated against it).
    """
    if table_res is None or not table_res.rows:
        return text_res
    if table_res.stated_total is None and text_res.stated_total is not None:
        table_res = ListResult(table_res.rows, text_res.stated_total, dob_dropped=table_res.dob_dropped)
        _validate(table_res)

    def score(r: ListResult) -> tuple[int, int]:
        return (1 if r.status == "ok" else 0, len(r.rows))

    return table_res if score(table_res) >= score(text_res) else text_res


def read_list(pages: list[str], tables: list[PageTable], *,
              roll_pattern: str = ROLL_DEFAULT) -> tuple[ListResult, str]:
    """All readings of one list; returns the best one and which reader it came from.

    "text" lines and "table" cells compete; a bare grid of roll numbers ("rolls") is
    read only when neither finds any row, so it can never displace a list with names.
    """
    text_res = extract_rows(pages, roll_pattern=roll_pattern)
    best, reader = text_res, "text"
    if tables:
        table_res = rows_from_tables(tables, roll_pattern=roll_pattern,
                                     heading_text=pages[0] if pages else "")
        best = best_result(text_res, table_res)
        reader = "text" if best is text_res else "table"
    if not best.rows:
        rolls = extract_roll_only(pages, roll_pattern=roll_pattern)
        if rolls.rows:
            return rolls, "rolls"
    return best, reader
