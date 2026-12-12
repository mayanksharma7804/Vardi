"""Load the cited entry catalogue (config/entries.yaml) for /eligible and /attempts.

Every entry rule and every cycle must carry a citation: an official PDF on a tracked
official host (exact hostname), with the page. A rule without a citation, or cited
from any other site, makes loading fail. This is how "every rule is cited" is enforced.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from vardi.catalog.attempts import Cycle, EntryRule, project_cycles
from vardi.check.domain import official_hosts
from vardi.config import CONFIG_DIR, load_sources

PROJECT_YEARS = 8  # far enough to cover every attempt of a 16-year-old


class Citation(BaseModel):
    url: str
    page: int = Field(ge=1)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    note: str = ""

    @field_validator("url")
    @classmethod
    def _official(cls, v: str, info: ValidationInfo) -> str:
        parts = urlsplit(v)
        hosts = (info.context or {}).get("official_hosts")
        host = (parts.hostname or "").lower().removeprefix("www.")
        if parts.scheme != "https":
            raise ValueError(f"citation must be an https URL: {v}")
        if hosts is not None and host not in hosts:
            raise ValueError(f"citation host {host} is not a tracked official source")
        return v


class EntrySpec(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str
    service: str
    flying: bool = False
    genders: list[str] = Field(default_factory=lambda: ["male", "female"])
    unmarried_only: bool = False
    qualification: str | None = None
    final_year_allowed: bool = True
    lesser_known: bool = False
    pitch: str = ""
    citation: Citation

    @field_validator("genders")
    @classmethod
    def _genders(cls, v: list[str]) -> list[str]:
        if not v or set(v) - {"male", "female"}:
            raise ValueError("genders must be a non-empty subset of [male, female]")
        return v

    def rule(self) -> EntryRule:
        return EntryRule(self.id, self.name, flying=self.flying, genders=frozenset(self.genders),
                         unmarried_only=self.unmarried_only, qualification=self.qualification,
                         final_year_allowed=self.final_year_allowed, lesser_known=self.lesser_known,
                         pitch=self.pitch)


class CycleSpec(BaseModel):
    entry: str
    label: str
    # The exam cycle this is, as Vardi's linker names it (e.g. "afcat-2027-1"), so the
    # admin is told when a notification disagrees with these dates.
    exam_key: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]*$")
    dob_min: date
    dob_max: date
    course_start: date
    apply_start: date | None = None
    apply_end: date | None = None
    citation: Citation

    @model_validator(mode="after")
    def _order(self) -> CycleSpec:
        if self.dob_min >= self.dob_max:
            raise ValueError(f"{self.label}: dob_min must be before dob_max")
        if self.apply_start and self.apply_end and self.apply_start > self.apply_end:
            raise ValueError(f"{self.label}: apply_start is after apply_end")
        if self.apply_end and self.apply_end >= self.course_start:
            raise ValueError(f"{self.label}: applications must close before the course starts")
        return self


class CatalogueFile(BaseModel):
    entries: list[EntrySpec] = Field(default_factory=list)
    cycles: list[CycleSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _refs(self) -> CatalogueFile:
        ids = [e.id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate entry id")
        for c in self.cycles:
            if c.entry not in ids:
                raise ValueError(f"cycle {c.label} refers to unknown entry {c.entry}")
        return self


def read_catalogue(path: Path | None = None, *, hosts: frozenset[str] | None = None) -> CatalogueFile:
    """The validated catalogue file (empty if it does not exist)."""
    path = path or CONFIG_DIR / "entries.yaml"
    if not path.exists():
        return CatalogueFile()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    hosts = hosts if hosts is not None else official_hosts(load_sources())
    return CatalogueFile.model_validate(data, context={"official_hosts": hosts})


def build(cat: CatalogueFile, today: date) -> tuple[list[EntryRule], list[Cycle]]:
    """Rules and cycles (known + projected up to PROJECT_YEARS ahead)."""
    flying = {e.id: e.flying for e in cat.entries}
    until = today + timedelta(days=365 * PROJECT_YEARS)
    cycles: list[Cycle] = []
    for e in cat.entries:
        known = [Cycle(c.entry, c.label, c.dob_min, c.dob_max, c.course_start, apply_end=c.apply_end,
                       flying=flying[c.entry], apply_start=c.apply_start)
                 for c in cat.cycles if c.entry == e.id]
        cycles += project_cycles(known, until)
    return [e.rule() for e in cat.entries], cycles


def load_catalogue(path: Path | None = None, *, hosts: frozenset[str] | None = None,
                   today: date | None = None) -> tuple[list[EntryRule], list[Cycle]]:
    """Rules and cycles (known + projected) from the cited catalogue; empty if the file is absent."""
    return build(read_catalogue(path, hosts=hosts), today or date.today())
