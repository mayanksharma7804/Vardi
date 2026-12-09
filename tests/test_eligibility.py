"""Eligibility buckets on synthetic entries and cycles (not real rules)."""

from datetime import date

from vardi.catalog.attempts import CpssStatus, Cycle, EntryRule, Profile
from vardi.catalog.eligibility import find_eligible

D = date
TODAY = D(2026, 12, 9)

RULES = [
    EntryRule("open-grad", "Open graduate entry", qualification="graduate"),
    EntryRule("later-grad", "Graduate entry opening later", qualification="graduate",
              lesser_known=True, pitch="No written exam; shortlisted on degree marks"),
    EntryRule("school", "10+2 entry", qualification="12th_pcm", unmarried_only=True),
    EntryRule("women-only", "Women-only entry", genders=frozenset({"female"})),
    EntryRule("fly", "Flying entry", flying=True, qualification="graduate"),
]
CYCLES = [
    Cycle("open-grad", "OG 01/2027", D(2002, 1, 2), D(2007, 1, 1), D(2027, 7, 1),
          apply_start=D(2026, 12, 1), apply_end=D(2026, 12, 30)),
    Cycle("later-grad", "LG Jan 28", D(2002, 1, 2), D(2007, 1, 1), D(2028, 1, 1),
          apply_start=D(2027, 5, 1), apply_end=D(2027, 6, 1)),
    Cycle("school", "S 2027", D(2008, 1, 2), D(2010, 7, 1), D(2028, 1, 1), apply_end=D(2027, 1, 31)),
    Cycle("women-only", "W 2027", D(2000, 1, 1), D(2008, 1, 1), D(2027, 9, 1), apply_end=D(2027, 3, 1)),
    Cycle("fly", "F 01/2027", D(2003, 1, 2), D(2007, 1, 1), D(2028, 1, 1),
          apply_start=D(2026, 12, 1), apply_end=D(2026, 12, 30), flying=True),
]


def _names(entries):
    return [e.rule.entry for e in entries]


def test_graduate_male_buckets():
    p = Profile(dob=D(2004, 5, 1), gender="male", qualifications=frozenset({"graduate", "12th_pcm"}))
    res = find_eligible(RULES, CYCLES, p, TODAY)
    assert _names(res.apply_now) == ["open-grad", "fly"]
    assert _names(res.upcoming) == ["later-grad"]
    assert _names(res.discover) == ["later-grad"]
    reasons = {r.entry: why for r, why in res.not_eligible}
    assert reasons["women-only"] == "not open to your gender"
    assert "age or qualification" in reasons["school"]


def test_cpss_failed_moves_flying_to_not_eligible():
    p = Profile(dob=D(2004, 5, 1), gender="male", qualifications=frozenset({"graduate"}),
                cpss=CpssStatus.FAILED)
    res = find_eligible(RULES, CYCLES, p, TODAY)
    assert "fly" not in _names(res.apply_now)
    assert any(r.entry == "fly" and "CPSS" in why for r, why in res.not_eligible)


def test_final_year_student_goes_to_future():
    later = CYCLES + [Cycle("open-grad", "OG 01/2029", D(2004, 1, 2), D(2009, 1, 1), D(2029, 7, 1),
                            apply_end=D(2028, 12, 30), projected=True)]
    p = Profile(dob=D(2006, 6, 1), gender="female", expected={"graduate": D(2029, 5, 31)})
    res = find_eligible(RULES, later, p, TODAY)
    assert "open-grad" in _names(res.future)
    assert res.future[0].attempts[0].note.endswith("estimate")
