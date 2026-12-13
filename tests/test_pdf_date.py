"""PDF CreationDate parsing (a fallback upload-time estimate for detection latency)."""

from datetime import UTC, datetime

from pdfgen import make_pdf

from vardi.docs.text import extract_text, parse_pdf_date


def test_pdf_date_forms():
    assert parse_pdf_date("D:20261201103000+05'30'") == datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
    assert parse_pdf_date("D:20261201103000Z") == datetime(2026, 12, 1, 10, 30, tzinfo=UTC)
    assert parse_pdf_date("D:20261201103000-02'00") == datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    assert parse_pdf_date("20261201") == datetime(2026, 11, 30, 18, 30, tzinfo=UTC)  # no zone: IST
    assert parse_pdf_date("D:2026") == datetime(2025, 12, 31, 18, 30, tzinfo=UTC)


def test_pdf_date_rejects_junk():
    for raw in (None, "", "yesterday", "D:20261341000000Z", "D:20261201250000Z", "D:20261201103000+99'00'"):
        assert parse_pdf_date(raw) is None, raw


def test_extract_text_reads_creation_date():
    pdf = make_pdf([["Notification text for the creation date test"]],
                   info={"CreationDate": "D:20261210091500+05'30'"})
    assert extract_text(pdf).created == datetime(2026, 12, 10, 3, 45, tzinfo=UTC)
    assert extract_text(make_pdf([["no metadata here at all, just text"]])).created is None
