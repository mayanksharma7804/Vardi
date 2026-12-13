"""Recognise which exam family and cycle a notice belongs to.

``link("Corrigendum: AFCAT 01/2027 last date extended")`` → ``afcat-2027-1``.
Every notice about the same cycle (notification, corrigendum, admit card, result,
merit list) gets the same key, which is what lets a corrigendum update the original.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from vardi.config import CONFIG_DIR
from vardi.detect.normalize import normalize_title

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_ROMAN = {"i": 1, "ii": 2, "1": 1, "2": 2}


@dataclass(frozen=True)
class Family:
    id: str
    patterns: tuple[re.Pattern, ...]
    cycle: str
    roll_pattern: str | None = None  # how this exam's roll numbers look, for list reading


@dataclass(frozen=True)
class Link:
    family: str
    cycle: str | None

    @property
    def key(self) -> str:
        return f"{self.family}-{self.cycle}" if self.cycle else self.family


@cache
def load_families(path: Path | None = None) -> tuple[Family, ...]:
    data = yaml.safe_load((path or CONFIG_DIR / "exams.yaml").read_text(encoding="utf-8"))
    out = []
    for f in data["families"]:
        pats = tuple(re.compile(rf"(?<![A-Za-z]){a}(?![A-Za-z])", re.IGNORECASE) for a in f["aliases"])
        roll = f.get("roll_pattern")
        if roll is not None:
            try:
                re.compile(roll)
            except re.error as e:
                raise ValueError(f"{f['id']}: roll_pattern is not a valid regex: {e}") from e
        out.append(Family(f["id"], pats, f["cycle"], roll))
    return tuple(out)


def roll_pattern_for(family_id: str | None, *, path: Path | None = None) -> str | None:
    """The family's roll-number regex from exams.yaml, or None to use the generic one."""
    if not family_id:
        return None
    return next((f.roll_pattern for f in load_families(path) if f.id == family_id), None)


def _year(y: str) -> int:
    return int(y) + 2000 if len(y) == 2 else int(y)


def _cycle_slash(t: str) -> str | None:
    m = re.search(r"(?<!\d)(0?[1-4])\s*/\s*((?:20)?\d{2})(?!\d)", t)
    return f"{_year(m.group(2))}-{int(m.group(1))}" if m else None


def _cycle_roman(t: str) -> str | None:
    m = (re.search(r"\(\s*(II|I|1|2)\s*\)\s*,?\s*(20\d{2})", t, re.IGNORECASE)
         or re.search(r"\b(II|I)\b\s*,?\s*(20\d{2})", t)
         or re.search(r"(20\d{2})\s*\(\s*(II|I|1|2)\s*\)", t, re.IGNORECASE))
    if not m:
        return None
    a, b = m.group(1), m.group(2)
    year, num = (b, a) if a.lower() in _ROMAN else (a, b)
    return f"{year}-{_ROMAN[num.lower()]}"


def _cycle_course(t: str, fam: Family) -> str | None:
    for p in fam.patterns:
        if m := p.search(t):
            tail = t[m.end():m.end() + 12]
            if n := re.match(r"\s*[-–]?\s*(\d{1,3})(?!\d)", tail):
                return n.group(1)
    return _cycle_month(t)


def _cycle_month(t: str) -> str | None:
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*'?((?:20)?\d{2})\b"
                  r"(?=\s*(course|batch|entry|intake|\(|$|[,;:.]|\s))", t, re.IGNORECASE)
    if not m:
        return None
    return f"{_year(m.group(2))}-{m.group(1).lower()}"


def _cycle_year(t: str) -> str | None:
    m = re.search(r"\b(20\d{2})\b", t)
    return m.group(1) if m else None


def link(title: str) -> Link | None:
    """The exam family + cycle this title is about, or None if unknown."""
    t = normalize_title(title)
    for fam in load_families():
        if not any(p.search(t) for p in fam.patterns):
            continue
        cycle = {
            "slash": lambda: _cycle_slash(t),
            "roman": lambda: _cycle_roman(t),
            "course": lambda f=fam: _cycle_course(t, f),
            "month": lambda: _cycle_month(t),
            "year": lambda: _cycle_year(t),
        }[fam.cycle]()
        return Link(fam.id, cycle)
    return None
