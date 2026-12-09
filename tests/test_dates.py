from datetime import date

import pytest

from vardi.extract.dates import find_dates, parse_date

D = date

CASES = [
    # numeric, day-first
    ("05.01.2027", D(2027, 1, 5)),
    ("5.1.2027", D(2027, 1, 5)),
    ("05/01/2027", D(2027, 1, 5)),
    ("05-01-2027", D(2027, 1, 5)),
    ("31.12.2026", D(2026, 12, 31)),
    ("01.12.26", D(2026, 12, 1)),
    ("1/7/27", D(2027, 7, 1)),
    ("12.05.2027", D(2027, 5, 12)),  # never month-first
    ("29.02.2028", D(2028, 2, 29)),  # leap year
    # English month names
    ("5th January 2027", D(2027, 1, 5)),
    ("5 January 2027", D(2027, 1, 5)),
    ("05 Jan 2027", D(2027, 1, 5)),
    ("05 Jan, 2027", D(2027, 1, 5)),
    ("05-Jan-2027", D(2027, 1, 5)),
    ("05-Jan-27", D(2027, 1, 5)),
    ("5-JAN-2027", D(2027, 1, 5)),
    ("1st Feb 2027", D(2027, 2, 1)),
    ("2nd March 2027", D(2027, 3, 2)),
    ("3rd Apr 2027", D(2027, 4, 3)),
    ("22nd May 2027", D(2027, 5, 22)),
    ("30 June 2027", D(2027, 6, 30)),
    ("1 Jul 2027", D(2027, 7, 1)),
    ("15 Aug. 2027", D(2027, 8, 15)),
    ("10 Sept 2027", D(2027, 9, 10)),
    ("10 Sep 2027", D(2027, 9, 10)),
    ("10 September 2027", D(2027, 9, 10)),
    ("2 Oct 2027", D(2027, 10, 2)),
    ("14 November 2027", D(2027, 11, 14)),
    ("25th December, 2026", D(2026, 12, 25)),
    ("5th of January 2027", D(2027, 1, 5)),
    ("January 5, 2027", D(2027, 1, 5)),
    ("Jan 05 2027", D(2027, 1, 5)),
    ("December 31, 2026", D(2026, 12, 31)),
    ("05 Jan '27", D(2027, 1, 5)),
    # Hindi months and Devanagari digits
    ("05 जनवरी 2027", D(2027, 1, 5)),
    ("5 फरवरी 2027", D(2027, 2, 5)),
    ("5 फ़रवरी 2027", D(2027, 2, 5)),
    ("१५ अगस्त २०२७", D(2027, 8, 15)),
    ("०५.०१.२०२७", D(2027, 1, 5)),
    ("10 सितंबर 2027", D(2027, 9, 10)),
    ("10 सितम्बर 2027", D(2027, 9, 10)),
    ("2 अक्टूबर 2027", D(2027, 10, 2)),
    ("14 नवंबर 2027", D(2027, 11, 14)),
    ("31 दिसम्बर 2026", D(2026, 12, 31)),
    ("1 जुलाई 2027", D(2027, 7, 1)),
    # embedded in sentences
    ("Online registration will close on 30 Dec 2026 (1700 hrs).", D(2026, 12, 30)),
    ("Last date: 06.01.2027 (Wednesday)", D(2027, 1, 6)),
    ("born not earlier than 02 Jan 2003", D(2003, 1, 2)),
    ("ऑनलाइन आवेदन की अंतिम तिथि 30.12.2026 है", D(2026, 12, 30)),
]


@pytest.mark.parametrize("text,expected", CASES)
def test_parse_date(text, expected):
    assert parse_date(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "31.02.2027",          # impossible date
        "30.13.2027",          # month 13
        "00.01.2027",          # day 0
        "29.02.2027",          # not a leap year
        "Roll No 2311045",     # plain number
        "Version 1.2.3",       # not a date
        "Advt No. 01/2027",    # advertisement number, not a date
        "AFCAT 01/2027",       # cycle label, not a date
        "Rs. 550/-",           # fee
        "05.01.1890",          # implausible year
        "",
    ],
)
def test_rejects_non_dates(text):
    assert parse_date(text) is None


def test_find_dates_spans_point_to_evidence():
    text = "Born not earlier than 02 Jan 2003 and not later than 01.01.2007."
    found = find_dates(text)
    assert [f.value for f in found] == [D(2003, 1, 2), D(2007, 1, 1)]
    for f in found:
        assert text[f.start:f.end] == f.raw
    assert found[0].raw == "02 Jan 2003" and found[1].raw == "01.01.2007"


def test_find_dates_devanagari_spans_preserve_original_text():
    text = "अंतिम तिथि: ०६.०१.२०२७"
    (m,) = find_dates(text)
    assert m.raw == "०६.०१.२०२७" and m.value == D(2027, 1, 6)


def test_parse_date_is_none_when_ambiguous_multiple():
    assert parse_date("from 01.12.2026 to 30.12.2026") is None
    assert len(find_dates("from 01.12.2026 to 30.12.2026")) == 2


def test_range_with_mixed_formats():
    found = find_dates("Applications open 1st Dec 2026 and close on 30/12/2026; exam on Feb 14, 2027.")
    assert [f.value for f in found] == [D(2026, 12, 1), D(2026, 12, 30), D(2027, 2, 14)]
