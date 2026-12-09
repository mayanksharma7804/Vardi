"""Download official documents and keep a content-addressed copy.

Each document is stored once as ``<sha256>.pdf``. The SHA-256 is shown with every alert,
powers the result-day cache, and lets ``/check`` prove a forwarded PDF is an exact copy
of an official one.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from vardi.fetch.client import FetchError, PoliteFetcher

DOCS_DIR = Path(__file__).resolve().parents[3] / "data" / "docs"
PDF_MAGIC = b"%PDF-"


class NotAPdf(FetchError):
    pass


@dataclass(frozen=True)
class StoredDoc:
    sha256: str
    path: Path
    size: int
    url: str
    last_modified: str | None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_pdf(data: bytes, url: str, *, docs_dir: Path = DOCS_DIR,
              last_modified: str | None = None) -> StoredDoc:
    # Some servers put a BOM or whitespace before the header; the spec allows 1 KiB.
    if PDF_MAGIC not in data[:1024]:
        raise NotAPdf(f"not a PDF (no %PDF header): {url}")
    digest = sha256_bytes(data)
    docs_dir.mkdir(parents=True, exist_ok=True)
    path = docs_dir / f"{digest}.pdf"
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)  # atomic: a crash never leaves a half-written document
    return StoredDoc(digest, path, len(data), url, last_modified)


async def download_pdf(fetcher: PoliteFetcher, url: str, *, docs_dir: Path = DOCS_DIR) -> StoredDoc:
    res = await fetcher.fetch(url)
    if res.status >= 400:
        raise FetchError(f"HTTP {res.status} for {url}")
    return store_pdf(res.content, res.url, docs_dir=docs_dir, last_modified=res.last_modified)
