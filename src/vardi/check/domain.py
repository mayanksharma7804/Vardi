"""Domain verdicts for `/check`: is a link on a tracked official host?

Never fetches or resolves anything (SSRF-safe): the verdict is computed from
the URL text alone. The wording never claims "100% genuine".
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit

from vardi.config import Source


class Verdict(StrEnum):
    OFFICIAL = "official"  # exact match with a tracked official host
    GOVERNMENT = "government"  # *.gov.in / *.nic.in (registration is restricted)
    LIKELY_FAKE = "likely_fake"  # imitates an official host
    SHORTENER = "shortener"  # hides the real destination; not resolved
    UNKNOWN = "unknown"


SHORTENERS = frozenset({
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "cutt.ly", "rb.gy", "is.gd", "shorturl.at",
    "tiny.cc", "ow.ly", "t.ly", "s.id", "rebrand.ly", "bitly.com", "v.gd", "shorte.st",
})
GOV_SUFFIXES = (".gov.in", ".nic.in")
RISKY_TLDS = frozenset({
    "online", "xyz", "top", "site", "info", "club", "live", "icu", "buzz", "shop", "click",
    "website", "space", "fun", "store", "in.net",
})
# Labels that say nothing about which organisation a host belongs to.
GENERIC_LABELS = frozenset({
    "www", "gov", "nic", "in", "cdac", "com", "org", "net", "co", "rect", "rectt",
    "recruitment", "join", "online", "portal",
})
# Common homoglyphs folded to one ASCII "skeleton" character.
_CONFUSABLES = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
    "ј": "j", "ѕ": "s", "ԁ": "d", "ɡ": "g", "ո": "n", "ν": "v", "ο": "o", "α": "a",
    "ι": "i", "κ": "k", "τ": "t", "ı": "i",
    "0": "o", "1": "l", "i": "l", "|": "l",
})


@dataclass(frozen=True)
class DomainVerdict:
    input: str
    host: str
    verdict: Verdict
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def message(self) -> str:
        return {
            Verdict.OFFICIAL: "Found on a tracked official source.",
            Verdict.GOVERNMENT: "Government domain (.gov.in/.nic.in), but not one Vardi tracks. Check it is the right site.",
            Verdict.LIKELY_FAKE: "Likely fake: this imitates an official site. Do not pay or enter details.",
            Verdict.SHORTENER: "Short link: the real destination is hidden. Vardi does not open it. Use the official site directly.",
            Verdict.UNKNOWN: "Not found on any tracked official source.",
        }[self.verdict]


def official_hosts(sources: Iterable[Source]) -> frozenset[str]:
    return frozenset(_bare(h) for s in sources for h in s.allowed_hosts)


def _bare(host: str) -> str:
    host = host.lower().rstrip(".")
    return host.removeprefix("www.")


def _decode_idn(host: str) -> str:
    labels = []
    for label in host.split("."):
        if label.startswith("xn--"):
            with contextlib.suppress(UnicodeError):
                label = label.encode("ascii").decode("idna")
        labels.append(label)
    return ".".join(labels)


def skeleton(text: str) -> str:
    s = unicodedata.normalize("NFKC", text).lower()
    s = s.replace("rn", "m").replace("vv", "w")
    return s.translate(_CONFUSABLES)


def _brands(hosts: Iterable[str]) -> dict[str, str]:
    """Distinctive label of each official host, e.g. joinindianarmy -> joinindianarmy.nic.in."""
    out: dict[str, str] = {}
    for h in hosts:
        for label in h.split("."):
            if label not in GENERIC_LABELS and len(label) >= 3:
                out[skeleton(label)] = h
    return out


def _imitates(host: str, brands: dict[str, str]) -> str | None:
    sk = skeleton(host)
    tokens = set(re.split(r"[.\-_]+", sk))
    squashed = re.sub(r"[^a-z]", "", sk)
    for brand, official in brands.items():
        if brand in tokens or (len(brand) >= 6 and brand in squashed):
            return official
    return None


def _parse_host(raw: str) -> tuple[str, list[str]]:
    reasons: list[str] = []
    text = raw.strip()
    if "://" not in text:
        text = "http://" + text
    parts = urlsplit(text)
    if "@" in parts.netloc:
        reasons.append("the link hides its real address after '@'")
    return (parts.hostname or "").rstrip("."), reasons


def check_domain(raw: str, hosts: frozenset[str]) -> DomainVerdict:
    host, reasons = _parse_host(raw)
    if not host:
        return DomainVerdict(raw, "", Verdict.UNKNOWN, ("not a web address",))

    try:
        ipaddress.ip_address(host)
        return DomainVerdict(raw, host, Verdict.UNKNOWN, (*reasons, "raw IP address instead of a site name"))
    except ValueError:
        pass

    decoded = _decode_idn(host)
    bare = _bare(decoded)
    if not decoded.isascii():
        reasons.append("uses non-English look-alike letters")

    if bare in hosts and decoded.isascii():
        return DomainVerdict(raw, decoded, Verdict.OFFICIAL, tuple(reasons))
    if bare in SHORTENERS:
        return DomainVerdict(raw, decoded, Verdict.SHORTENER, tuple(reasons))
    if decoded.isascii() and (bare.endswith(GOV_SUFFIXES) or bare in ("gov.in", "nic.in")):
        return DomainVerdict(raw, decoded, Verdict.GOVERNMENT, tuple(reasons))

    tld = ".".join(bare.split(".")[-2:]) if bare.endswith(".in.net") else bare.rsplit(".", 1)[-1]
    if tld in RISKY_TLDS:
        reasons.append(f"cheap or unusual domain ending '.{tld}'")

    imitated = _imitates(decoded, _brands(hosts))
    if imitated:
        reasons.insert(0, f"looks like {imitated} but is a different site")
        return DomainVerdict(raw, decoded, Verdict.LIKELY_FAKE, tuple(reasons))
    return DomainVerdict(raw, decoded, Verdict.UNKNOWN, tuple(reasons))
