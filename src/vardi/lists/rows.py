"""Extract candidate rows from result / merit list text, and validate them.

Lists (written results, merit lists, marks of recommended candidates, final selection
lists) are mostly text tables: ``S.No  Roll No  Name  [marks...]  [DOB]``. Rows are read
line by line; validators are the accuracy guarantee:

- serial numbers are continuous,
- roll numbers match the expected format,
- no duplicate roll numbers,
- the row count equals the total stated in the heading ("744 candidates").

If any check fails the list is marked ``partial`` and every lookup says so.
DOB columns are dropped at ingest (data minimisation): they are never stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vardi.extract.dates import find_dates

ROLL_DEFAULT = r"[A-Z]{0,3}\d{5,10}"

_STATED_TOTAL = [
    re.compile(r"(?i)\b(\d{1,5})\s+candidates\b"),
    re.compile(r"(?i)\b(\d{1,5})\s+names\b"),
    # "Total: 744" / "Total no. of candidates = 744" — a separator is required so the
    # "Total" column header of a marks table is not mistaken for a count.
    re.compile(r"(?i)\btotal(?:\s+no\.?\s+of\s+candidates)?[ \t]*[:=][ \t]*(\d{1,5})\b"),
]


@dataclass(frozen=True)
class Row:
    serial: int | None
    roll: str
    name: str
    numbers: tuple[float, ...]  # marks / ranks in the order they appear
    page: int
    line: int


@dataclass
class ListResult:
    rows: list[Row]
    stated_total: int | None
    problems: list[str] = field(default_factory=list)
    dob_dropped: int = 0

    @property
    def status(self) -> str:
        return "ok" if not self.problems else "partial"


def _row_regex(roll: str) -> re.Pattern:
    return re.compile(
        rf"^\s*(?:(?P<serial>\d{{1,5}})[.)]?\s+)?(?P<roll>{roll})\s+"
        r"(?P<name>[A-Za-z][A-Za-z.'\u2019`\- ]{1,80}?)"
        r"(?P<rest>(?:\s+[\d./-]+)*)\s*$"
    )


def find_stated_total(text: str) -> int | None:
    for rx in _STATED_TOTAL:
        if m := rx.search(text):
            return int(m.group(1))
    return None


def extract_rows(pages: list[str], *, roll_pattern: str = ROLL_DEFAULT) -> ListResult:
    rx = _row_regex(roll_pattern)
    rows: list[Row] = []
    dropped = 0
    for pno, text in enumerate(pages, start=1):
        for lno, line in enumerate(text.splitlines(), start=1):
            m = rx.match(line)
            if not m:
                continue
            rest = m.group("rest") or ""
            # Drop any date-of-birth-like value before it is ever stored.
            if find_dates(rest):
                dropped += 1
                for d in find_dates(rest):
                    rest = rest.replace(d.raw, " ")
            nums = tuple(float(x) for x in re.findall(r"\d+(?:\.\d+)?", rest))
            name = " ".join(m.group("name").replace("\u2019", "'").replace("`", "'").split()).strip(" .-")
            if len(name) < 2:
                continue
            serial = int(m.group("serial")) if m.group("serial") else None
            rows.append(Row(serial, m.group("roll"), name.upper(), nums, pno, lno))
    stated = find_stated_total("\n".join(pages[:1])) if pages else None
    res = ListResult(rows, stated, dob_dropped=dropped)
    _validate(res)
    return res


_SPLIT = re.compile(r"[\s,;|]+")


def extract_roll_only(pages: list[str], *, roll_pattern: str = ROLL_DEFAULT) -> ListResult:
    """Lists that are only a grid of roll numbers (e.g. UPSC written results).

    A page counts only when roll-number lines make up at least half of its lines, so a
    notice with a phone number or a PIN code is not read as a list. Names are empty.
    """
    rx = re.compile(rf"^(?:{roll_pattern})$")
    rows: list[Row] = []
    for pno, text in enumerate(pages, start=1):
        lines = text.splitlines()
        filled = sum(1 for ln in lines if ln.strip())
        hits = []
        for lno, line in enumerate(lines, start=1):
            toks = [t.upper() for t in _SPLIT.split(line.strip()) if t]
            if toks and all(rx.match(t) for t in toks):
                hits.append((lno, toks))
        if not hits or 2 * len(hits) < filled or sum(len(t) for _, t in hits) < 3:
            continue
        rows += [Row(None, tok, "", (), pno, lno) for lno, toks in hits for tok in toks]
    res = ListResult(rows, find_stated_total("\n".join(pages[:1])) if pages else None)
    _validate(res)
    return res


def _validate(res: ListResult) -> None:
    rows = res.rows
    if not rows:
        res.problems.append("no rows recognised")
        return
    serials = [r.serial for r in rows if r.serial is not None]
    if serials:
        gaps = [(a, b) for a, b in zip(serials, serials[1:], strict=False) if b != a + 1]
        if gaps:
            res.problems.append(f"serial numbers not continuous (first gap {gaps[0][0]}→{gaps[0][1]})")
    seen: set[str] = set()
    dups = {r.roll for r in rows if r.roll in seen or seen.add(r.roll)}
    if dups:
        res.problems.append(f"{len(dups)} duplicate roll numbers")
    if res.stated_total is not None and res.stated_total != len(rows):
        res.problems.append(f"parsed {len(rows)} rows but the list says {res.stated_total}")


@dataclass(frozen=True)
class Lookup:
    found: bool
    row: Row | None
    message: str


def find_roll(res: ListResult, roll: str, list_name: str) -> Lookup:
    roll = roll.strip().upper()
    for r in res.rows:
        if r.roll.upper() == roll:
            msg = f"Roll no {roll} is in {list_name}" + (f": {r.name}" if r.name else "") + f", page {r.page}"
            if r.serial is not None:
                msg += f", S.No {r.serial}"
            if res.status != "ok":
                msg += " (warning: this list was only partly read; confirm in the official PDF)"
            return Lookup(True, r, msg)
    # Never say "you failed": our parse may have missed the row.
    return Lookup(False, None,
                  f"Roll no {roll} was not found in our reading of {list_name}. "
                  "Please check the official PDF yourself.")
