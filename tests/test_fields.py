"""Field extraction on synthetic notice text (real PDFs join the eval set later)."""

from datetime import date

from vardi.extract.fields import extract_fields

PAGE1 = """
INDIAN AIR FORCE — AFCAT 01/2027 (illustrative test text)
Online registration will open on 01 Dec 2026 and online registration will close on 30 Dec 2026 (2359 hrs).
Date of examination: 14 Feb 2027 (tentative).
"""
PAGE2 = """
AGE LIMIT
Flying Branch: 20 to 24 years as on 01 Jan 2028, i.e. born not earlier than 02 Jan 2004 and not later than
01 Jan 2008 (both dates inclusive).
Examination fee of Rs. 550 + GST is payable online.
"""


def test_extracts_all_fields_with_page_and_snippet():
    res = extract_fields([PAGE1, PAGE2])
    f = res.fields
    assert f["apply_start"].value == date(2026, 12, 1)
    assert f["apply_end"].value == date(2026, 12, 30)
    assert f["exam_date"].value == date(2027, 2, 14)
    assert f["dob_window"].value == (date(2004, 1, 2), date(2008, 1, 1))
    assert f["dob_window"].page == 2
    assert f["fee"].value == 550
    assert "30 Dec 2026" in f["apply_end"].snippet
    assert set(res.shown_fields()) == {"apply_start", "apply_end", "exam_date", "dob_window", "fee"}
    assert res.warnings == []


def test_last_date_variants():
    for text in [
        "Last date for receipt of online applications: 06.01.2027",
        "Closing date of online application is 6th January 2027.",
        "The application window will close on 06-Jan-2027.",
        "ऑनलाइन आवेदन की अंतिम तिथि 06.01.2027 है।",
    ]:
        res = extract_fields([text])
        assert res.fields["apply_end"].value == date(2027, 1, 6), text


def test_abstains_on_conflicting_values():
    text = ("Entry A: last date 30.12.2026. Entry B: last date 15.01.2027.")
    res = extract_fields([text])
    assert res.fields["apply_end"].confidence < 0.75
    assert "apply_end" not in res.shown_fields()
    assert any("conflicting" in w for w in res.warnings)


def test_sanity_check_open_after_close_is_hidden():
    text = "Applications will open on 30 Dec 2026. Last date: 01.12.2026."
    res = extract_fields([text])
    assert "apply_start" not in res.shown_fields() and "apply_end" not in res.shown_fields()


def test_sanity_check_implausible_dob_window():
    text = ("Last date: 30.12.2026. Candidates born not earlier than 02 Jan 1950 and not later than "
            "01 Jan 1960 are eligible.")
    res = extract_fields([text])
    assert "dob_window" not in res.shown_fields()


def test_no_anchor_no_field():
    res = extract_fields(["Photo gallery of the passing out parade held on 14.12.2026."])
    assert res.fields == {}


def test_fee_exemption_noted():
    res = extract_fields(["SC/ST candidates are exempted from payment of fee."])
    assert res.fields["fee_note"].value == "exemption mentioned"
    assert "fee_note" not in res.shown_fields()
