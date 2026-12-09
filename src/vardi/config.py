"""Load and validate Vardi configuration files (config/*.yaml)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

Category = Literal["army", "navy", "airforce", "coastguard", "upsc", "ssc", "capf", "other"]


class CssSelectors(BaseModel):
    """Selectors for the css-config parser. All selectors are CSS (via BeautifulSoup)."""

    row: str = Field(description="Selector for one notice row/item")
    title: str | None = Field(default=None, description="Selector inside row; default: row text")
    link: str | None = Field(default="a[href]", description="Selector inside row for the link")
    date: str | None = Field(default=None, description="Selector inside row for the date text")


class Source(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str
    category: Category
    url: str
    allowed_hosts: list[str] = Field(default_factory=list)
    parser: Literal["generic", "css"] = "generic"
    selectors: CssSelectors | None = None
    interval_min: int = Field(default=15, ge=5, le=1440)
    enabled: bool = True
    verified: bool = Field(default=False, description="URL manually verified in a browser")
    notes: str = ""

    @field_validator("url")
    @classmethod
    def _https_url(cls, v: str) -> str:
        parts = urlsplit(v)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError(f"invalid URL: {v}")
        return v

    @model_validator(mode="after")
    def _defaults(self) -> Source:
        host = urlsplit(self.url).hostname or ""
        if not self.allowed_hosts:
            self.allowed_hosts = [host]
        elif host not in self.allowed_hosts:
            raise ValueError(f"{self.id}: URL host {host} must be in allowed_hosts")
        if self.parser == "css" and self.selectors is None:
            raise ValueError(f"{self.id}: parser 'css' needs selectors")
        return self

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""


class SourcesFile(BaseModel):
    sources: list[Source]

    @model_validator(mode="after")
    def _unique_ids(self) -> SourcesFile:
        seen: set[str] = set()
        for s in self.sources:
            if s.id in seen:
                raise ValueError(f"duplicate source id: {s.id}")
            seen.add(s.id)
        return self


def load_sources(path: Path | None = None) -> list[Source]:
    path = path or CONFIG_DIR / "sources.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return SourcesFile.model_validate(data).sources


def get_source(source_id: str, path: Path | None = None) -> Source:
    for s in load_sources(path):
        if s.id == source_id:
            return s
    raise KeyError(f"unknown source: {source_id}")
