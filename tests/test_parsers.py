from pathlib import Path

from vardi.config import CssSelectors, Source
from vardi.parse.parsers import parse_css, parse_generic, parse_page

FIXTURE = (Path(__file__).parent / "fixtures" / "html" / "sample_notices.html").read_text("utf-8")
BASE = "https://portal.example.gov.in/whats-new/"


def _source(**kw) -> Source:
    return Source(id="sample", name="Sample", category="airforce",
                  url="https://portal.example.gov.in/whats-new/", **kw)


def test_generic_parser_finds_notices_and_skips_noise():
    items = parse_generic(FIXTURE, BASE, _source())
    titles = [i.title for i in items]
    assert "AFCAT 01/2027 Notification" in titles  # badge text removed
    assert any(t.startswith("Corrigendum") for t in titles)
    assert any("Merit list for courses commencing Jun 2026" in t for t in titles)  # "Click here" row text
    assert "Written Result AFCAT 02/2026" in titles
    assert not any("Photo Gallery" in t or "Home" == t or "Privacy" in t for t in titles)
    assert not any("Share on social media" in t for t in titles)  # off-site link
    urls = {i.url for i in items}
    assert "https://portal.example.gov.in/docs/AFCAT_01_2027_Notification.pdf" in urls
    assert "https://portal.example.gov.in/whats-new/docs/Corrigendum_AFCAT.pdf" in urls  # utm dropped


def test_css_parser_reads_rows_with_dates():
    src = _source(parser="css", selectors=CssSelectors(row="table.notices tr", title="td:nth-of-type(2)", date="td.dt"))
    items = parse_css(FIXTURE, BASE, src)
    by_title = {i.title: i for i in items}
    afcat = by_title["AFCAT 01/2027 Notification"]
    assert afcat.date_text == "01.12.2026"
    assert afcat.url.endswith("/docs/AFCAT_01_2027_Notification.pdf")
    social = next(i for i in items if "social media" in i.title)
    assert social.url is None  # off-site link dropped, item kept
    assert len(items) == 4  # header row (S.No/Title/Date) is too short to be a notice? -> "Title" <6 chars


def test_parse_page_falls_back_when_css_finds_nothing():
    src = _source(parser="css", selectors=CssSelectors(row="div.does-not-exist"))
    res = parse_page(FIXTURE, BASE, src)
    assert res.fell_back and res.parser_used == "generic" and res.items


def test_parse_is_stable_across_cosmetic_changes():
    changed = FIXTURE.replace("Visitors: 987654", "Visitors: 987999").replace("NEW!", "")
    a = {i.key for i in parse_generic(FIXTURE, BASE, _source())}
    b = {i.key for i in parse_generic(changed, BASE, _source())}
    assert a == b
