"""Cited entry catalogue: loading, projection, and refusal of uncited or unofficial rules."""

from datetime import date
from textwrap import dedent

import pytest
from pydantic import ValidationError

from vardi.catalog.entries import load_catalogue

HOSTS = frozenset({"afcat.cdac.in", "joinindiannavy.gov.in"})
TODAY = date(2026, 12, 13)

VALID = dedent("""
    entries:
      - id: test-flying
        name: Test Flying Entry
        service: airforce
        flying: true
        qualification: graduate
        citation: {url: "https://afcat.cdac.in/AFCAT/test-notification.pdf", page: 3}
      - id: test-navy
        name: Test Navy Entry
        service: navy
        genders: [male]
        lesser_known: true
        pitch: "Synthetic pitch"
        citation: {url: "https://www.joinindiannavy.gov.in/files/test.pdf", page: 1}
    cycles:
      - entry: test-flying
        label: "Test 01/2026"
        dob_min: 2002-01-02
        dob_max: 2006-01-01
        course_start: 2027-01-01
        apply_end: 2025-12-30
        citation: {url: "https://afcat.cdac.in/AFCAT/old.pdf", page: 4}
      - entry: test-flying
        label: "Test 02/2026"
        dob_min: 2002-07-02
        dob_max: 2006-07-01
        course_start: 2027-07-01
        apply_start: 2026-06-01
        apply_end: 2026-06-30
        citation: {url: "https://afcat.cdac.in/AFCAT/test-notification.pdf", page: 4}
""")


def _load(tmp_path, text):
    p = tmp_path / "entries.yaml"
    p.write_text(text, encoding="utf-8")
    return load_catalogue(p, hosts=HOSTS, today=TODAY)


def test_missing_file_means_empty_catalogue(tmp_path):
    assert load_catalogue(tmp_path / "nope.yaml", hosts=HOSTS) == ([], [])


def test_valid_catalogue_loads_and_projects(tmp_path):
    rules, cycles = _load(tmp_path, VALID)
    assert [r.entry for r in rules] == ["test-flying", "test-navy"]
    assert rules[0].flying and rules[1].genders == {"male"} and rules[1].lesser_known
    flying = [c for c in cycles if c.entry == "test-flying"]
    assert [c.projected for c in flying[:3]] == [False, False, True]
    assert all(c.flying for c in flying)
    # 6-month pattern learned from the two known cycles
    assert flying[2].course_start == date(2028, 1, 1) and flying[2].apply_start == date(2026, 12, 1)
    assert not [c for c in cycles if c.entry == "test-navy"]  # no cycle known yet → none invented


@pytest.mark.parametrize(("old", "new", "message"), [
    ('    citation: {url: "https://www.joinindiannavy.gov.in/files/test.pdf", page: 1}\n', "", "citation"),
    ("https://afcat.cdac.in/AFCAT/test-notification.pdf\", page: 3",
     "https://www.ssbcrack.com/afcat.html\", page: 3", "not a tracked official source"),
    ("https://afcat.cdac.in/AFCAT/test-notification.pdf\", page: 3",
     "https://cdac.in/afcat.pdf\", page: 3", "not a tracked official source"),
    ("https://afcat.cdac.in/AFCAT/test-notification.pdf\", page: 3",
     "http://afcat.cdac.in/AFCAT/x.pdf\", page: 3", "https"),
    ("  - entry: test-flying\n    label: \"Test 02/2026\"", "  - entry: test-nothing\n    label: \"Test 02/2026\"",
     "unknown entry"),
    ("dob_min: 2002-07-02", "dob_min: 2007-07-02", "dob_min must be before dob_max"),
    ("genders: [male]", "genders: [other]", "genders"),
])
def test_bad_catalogue_is_refused(tmp_path, old, new, message):
    assert old in VALID
    with pytest.raises(ValidationError, match=message):
        _load(tmp_path, VALID.replace(old, new, 1))


def test_example_file_is_not_loaded_as_data():
    # the shipped example is all comments, so it can never leak placeholder rules
    from vardi.config import CONFIG_DIR

    assert load_catalogue(CONFIG_DIR / "entries.example.yaml", hosts=HOSTS) == ([], [])
