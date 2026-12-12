"""/check: matching a forwarded message against notices seen on official sites."""

from datetime import UTC, datetime, timedelta

from vardi.bot.commands import BotContext, handle
from vardi.check.match import NOT_FOUND, match_items, match_lines, words
from vardi.check.scam import strip_links
from vardi.db.models import Item, SourceState, init_db, make_engine
from vardi.detect.normalize import normalize_title

NOW = datetime(2026, 12, 13, 4, 0, tzinfo=UTC)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add_all([SourceState(id="afcat", status="ok"), SourceState(id="upsc", status="ok")])
    s.flush()
    return s


def _item(s, iid, title, *, source="afcat", days_ago=3, sha=None, now=NOW):
    s.add(Item(id=iid, source_id=source, key=f"k{iid}", title_raw=title, title_norm=normalize_title(title),
               type="notification", type_conf=0.9, first_seen_at=now - timedelta(days=days_ago),
               document_sha256=sha))
    s.flush()


def test_words():
    assert words("AFCAT 01/2027 Notification for the Flying Branch") == {
        "afcat", "01/2027", "notification", "flying", "branch"}
    assert "a" not in words("a b 7") and "7" in words("a b 7")


def test_forwarded_message_matches_official_title():
    s = _session()
    _item(s, 1, "AFCAT 01/2027 Notification (Flying, Ground Duty)", sha="ab" * 32)
    _item(s, 2, "CDS (I) 2027 Notification", source="upsc")
    _item(s, 3, "AFCAT 01/2025 Notification (Flying, Ground Duty)", days_ago=500)  # too old
    msg = "🔥 AFCAT 01/2027 notification out! Flying and Ground Duty, apply before 30 Dec. Share with friends"
    [m] = match_items(s, msg, now=NOW)
    assert m.item_id == 1 and m.share == 1.0
    assert m.render().endswith("(afcat, first seen 10 Dec 2026) · /doc 1")


def test_partial_overlap_and_short_titles_do_not_match():
    s = _session()
    _item(s, 1, "AFCAT 01/2027 Notification (Flying, Ground Duty)")
    _item(s, 2, "Notification")  # too short to ever match
    assert match_items(s, "AFCAT 02/2027 notification for ground duty posts", now=NOW) == []
    assert match_lines(s, "AFCAT 02/2027 notification for ground duty posts", now=NOW) == [NOT_FOUND]


def test_bare_link_is_not_text_matched():
    s = _session()
    assert strip_links("see https://afcat-gov.online/apply now").split() == ["see", "now"]
    assert match_lines(s, "https://afcat-gov.online/apply-now", now=NOW) == []


def test_check_command_shows_match():
    s = _session()
    # /check uses the real clock, so the notice is "seen" now
    _item(s, 1, "Indian Navy 10+2 B.Tech Cadet Entry Scheme January 2028 course", days_ago=0, now=datetime.now(UTC))
    ctx = BotContext(official_hosts=frozenset({"www.joinindiannavy.gov.in"}))
    out = handle(s, 9, "/check Navy 10+2 B.Tech cadet entry scheme January 2028 course apply now", ctx)
    assert "📄 Matches a notice on a tracked official site" in out
    assert out.rstrip().endswith("Always confirm on the official website.")
