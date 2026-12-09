"""Normalise notice titles and URLs, and compute stable item keys.

Change detection works on normalised items (never on the whole page), so cosmetic
page changes — a blinking "NEW" badge, a visitor counter, extra whitespace — do not
produce false "new notice" alerts.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

# Query parameters that never identify a document (tracking / session noise).
_NOISE_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "jsessionid", "phpsessid", "sessionid", "sid", "_", "t", "ts",
}

# Badge text sites sprinkle around new items ("NEW!", "new.gif" alt text, "नया").
_BADGE_RE = re.compile(r"(?i)(\bnew\b\s*!*|\bnew\s*gif\b|\bblink\b|\(\s*new\s*\)|नया|नवीन)")
_WS_RE = re.compile(r"\s+")


def normalize_title(title: str) -> str:
    """NFKC, drop badge words, collapse whitespace, strip punctuation at the ends."""
    t = unicodedata.normalize("NFKC", title or "")
    t = _BADGE_RE.sub(" ", t)
    t = _WS_RE.sub(" ", t).strip(" \t\n-–—:|•*")
    return t


def canonical_url(href: str, base: str | None = None) -> str:
    """Absolute URL with lower-case host, no fragment, no noise params, sorted query."""
    url = urljoin(base, href.strip()) if base else href.strip()
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    # Session ids embedded in the path, e.g. ";jsessionid=ABC".
    path = re.sub(r"(?i);jsessionid=[^/?#]*", "", path)
    query = urlencode(
        sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
               if k.lower() not in _NOISE_PARAMS)
    )
    return urlunsplit((scheme, host, path, query, ""))


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ParsedItem:
    """One notice row as a parser saw it."""

    title: str
    url: str | None = None
    date_text: str | None = None

    @property
    def title_norm(self) -> str:
        return normalize_title(self.title)

    @property
    def key(self) -> str:
        """Stable identity: the canonical URL if there is one, else title + date."""
        if self.url and not self.url.lower().startswith(("javascript:", "mailto:")):
            return _sha1("u|" + self.url)
        return _sha1("t|" + self.title_norm.casefold() + "|" + (self.date_text or "").strip())
