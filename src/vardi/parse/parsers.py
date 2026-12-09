"""Turn a notices page (HTML) into ParsedItems.

Two parsers:
- ``css``: precise, row-by-row, driven by the source's ``selectors`` config.
- ``generic``: fallback that collects every link that looks like a notice or a document.

``parse_page`` runs the configured parser and falls back to ``generic`` when the
configured one returns nothing (a strong sign the site layout changed).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from vardi.config import Source
from vardi.detect.normalize import ParsedItem, canonical_url, normalize_title

_DOC_EXT_RE = re.compile(r"(?i)\.(pdf|docx?|xlsx?|jpe?g|png)(\?|$)")
_NOTICE_WORDS_RE = re.compile(
    r"(?i)notification|advertisement|advt|recruitment|vacanc|result|merit|admit|call letter|"
    r"answer key|corrigendum|addendum|cut[\s-]?off|marks|schedule|interview|selection|"
    r"joining|entry|exam|notice|अधिसूचना|विज्ञापन|परिणाम|भर्ती|प्रवेश|शुद्धि"
)
_NAV_WORDS_RE = re.compile(
    r"(?i)^(home|about( us)?|contact( us)?|faqs?|sitemap|login|register|help|feedback|"
    r"privacy policy|disclaimer|terms|screen reader|skip to main content|hindi|english|"
    r"हिन्दी|हिंदी|a\+|a-|a)$"
)
_GENERIC_ANCHOR_RE = re.compile(
    r"(?i)^(click here|click|here|download|view|view details|details|read more|more|link|pdf|"
    r"open|see more|यहाँ क्लिक करें|डाउनलोड)$"
)
_DATE_RE = re.compile(
    r"\b(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}(st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|"
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b"
)
_MIN_TITLE_LEN = 6


@dataclass
class ParseResult:
    items: list[ParsedItem]
    parser_used: str
    fell_back: bool = False
    warnings: list[str] = field(default_factory=list)


def _text(el: Tag | None) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def _host_allowed(url: str, source: Source) -> bool:
    return (urlsplit(url).hostname or "").lower() in {h.lower() for h in source.allowed_hosts}


def _row_date(row: Tag) -> str | None:
    m = _DATE_RE.search(_text(row))
    return m.group(0) if m else None


def _row_title(parent: Tag, anchor: Tag) -> str:
    """Row text minus the generic anchor text and any dates/serial numbers."""
    text = _text(parent).replace(_text(anchor), " ")
    text = _DATE_RE.sub(" ", text)
    text = re.sub(r"^\s*\d{1,4}[.)]?\s+", "", text)
    return normalize_title(text)


def _dedupe(items: list[ParsedItem]) -> list[ParsedItem]:
    seen: set[str] = set()
    out: list[ParsedItem] = []
    for it in items:
        if it.key not in seen:
            seen.add(it.key)
            out.append(it)
    return out


def parse_css(html: str, base_url: str, source: Source) -> list[ParsedItem]:
    sel = source.selectors
    if sel is None:
        raise ValueError(f"{source.id}: css parser needs selectors")
    soup = BeautifulSoup(html, "lxml")
    items: list[ParsedItem] = []
    for row in soup.select(sel.row):
        title_el = row.select_one(sel.title) if sel.title else row
        title = normalize_title(_text(title_el))
        if len(title) < _MIN_TITLE_LEN:
            continue
        url = None
        link_el = row.select_one(sel.link) if sel.link else None
        if link_el is not None and link_el.get("href"):
            url = canonical_url(str(link_el["href"]), base_url)
            if not _host_allowed(url, source):
                # Off-site link (e.g. a social share button): keep the item, drop the link.
                url = None
        date_text = _text(row.select_one(sel.date)) if sel.date else _row_date(row)
        items.append(ParsedItem(title=title, url=url, date_text=date_text or None))
    return _dedupe(items)


def parse_generic(html: str, base_url: str, source: Source) -> list[ParsedItem]:
    """Collect links that point to documents or whose text reads like a notice."""
    soup = BeautifulSoup(html, "lxml")
    for junk in soup.select("script, style, noscript, header nav, footer"):
        junk.decompose()
    items: list[ParsedItem] = []
    for a in soup.select("a[href]"):
        href = str(a["href"]).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = canonical_url(href, base_url)
        if not _host_allowed(url, source):
            continue
        title = normalize_title(_text(a) or str(a.get("title") or ""))
        is_doc = bool(_DOC_EXT_RE.search(url))
        if (len(title) < _MIN_TITLE_LEN or _NAV_WORDS_RE.match(title)
                or _GENERIC_ANCHOR_RE.match(title)):
            if not is_doc:
                continue
            # Document link with a useless anchor text ("Click here"): use the row's text.
            parent = a.find_parent(["tr", "li", "p", "div"])
            title = _row_title(parent, a) if parent else title
            if len(title) < _MIN_TITLE_LEN:
                continue
        if not is_doc and not _NOTICE_WORDS_RE.search(title):
            continue
        parent = a.find_parent(["tr", "li"])
        items.append(ParsedItem(title=title, url=url, date_text=_row_date(parent) if parent else None))
    return _dedupe(items)


def parse_page(html: str, base_url: str, source: Source) -> ParseResult:
    if source.parser == "css":
        items = parse_css(html, base_url, source)
        if items:
            return ParseResult(items, "css")
        fallback = parse_generic(html, base_url, source)
        return ParseResult(fallback, "generic", fell_back=True,
                           warnings=["css parser returned 0 items; used generic fallback"])
    return ParseResult(parse_generic(html, base_url, source), "generic")
