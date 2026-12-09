"""Attempts calculator on synthetic cycles (real windows come from cited notifications)."""

from datetime import date

from vardi.catalog.attempts import (
    CpssStatus,
    Cycle,
    EntryRule,
    Profile,
    attempts_for_entry,
    attempts_report,
    project_cycles,
)

D = date
TODAY = D(2026, 12, 9)

# Synthetic "flying" entry, two cycles a year, 20–24 age band at course start.
FLY = EntryRule("demo-flying", "Demo Flying", flying=True, qualification="graduate")
GROUND = EntryRule("demo-ground", "Demo Ground", qualification="graduate")
SCHOOL = EntryRule("demo-12th", "Demo 10+2 entry", genders=frozenset({"male", "female"}),
                   unmarried_only=True, qualification="12th_pcm")


def _fly_cycles():
    known = [
        Cycle("demo-flying", "Demo 01/2027", D(2004, 1, 2), D(2008, 1, 1), D(2028, 1, 1),
              apply_end=D(2026, 12, 30), flying=True),
        Cycle("demo-flying", "Demo 02/2027", D(2004, 7, 2), D(2008, 7, 1), D(2028, 7, 1),
              apply_end=D(2027, 6, 30), flying=True),
    ]
    return project_cycles(known, until=D(2034, 12, 31))


def test_projection_learns_six_month_period_and_marks_estimates():
    cycles = _fly_cycles()
    assert [c.projected for c in cycles[:3]] == [False, False, True]
    third = cycles[2]
    assert third.course_start == D(2029, 1, 1)
    assert (third.dob_min, third.dob_max) == (D(2005, 1, 2), D(2009, 1, 1))
    assert third.apply_end == D(2027, 12, 30)


def test_projection_single_cycle_assumes_yearly():
    only = project_cycles([Cycle("x", "X 2027", D(2008, 1, 2), D(2011, 1, 1), D(2028, 1, 1))],
                          until=D(2028, 12, 31))
    assert len(only) == 1  # next yearly cycle (2029) is beyond `until`
    cycles = project_cycles([Cycle("x", "X 2027", D(2008, 1, 2), D(2011, 1, 1), D(2028, 1, 1))],
                            until=D(2030, 1, 1))
    assert [c.course_start for c in cycles] == [D(2028, 1, 1), D(2029, 1, 1), D(2030, 1, 1)]


def test_attempts_count_and_last_attempt():
    p = Profile(dob=D(2005, 3, 15), gender="male", qualifications=frozenset({"graduate"}))
    res = attempts_for_entry(FLY, _fly_cycles(), p, TODAY)
    # eligible while dob_min <= 2005-03-15: windows starting 2004-01, 2004-07, 2005-01
    assert res.count == 3
    assert res.attempts[0].cycle.label == "Demo 01/2027"
    assert res.last.cycle.course_start == D(2029, 1, 1) and res.last.note == "estimate"


def test_closed_applications_are_not_counted():
    p = Profile(dob=D(2005, 3, 15), gender="male", qualifications=frozenset({"graduate"}))
    later = attempts_for_entry(FLY, _fly_cycles(), p, D(2027, 1, 15))
    assert later.attempts[0].cycle.label == "Demo 02/2027"


def test_final_year_student_counts_from_cycle_after_graduation():
    p = Profile(dob=D(2006, 6, 1), gender="female", expected={"graduate": D(2028, 6, 30)})
    res = attempts_for_entry(FLY, _fly_cycles(), p, TODAY)
    assert res.attempts and res.attempts[0].cycle.course_start >= D(2028, 7, 1)
    assert "completed by" in res.attempts[0].note


def test_cpss_failed_closes_flying_only():
    p = Profile(dob=D(2005, 3, 15), gender="male", qualifications=frozenset({"graduate"}),
                cpss=CpssStatus.FAILED)
    ground = [Cycle("demo-ground", "G 01/2027", D(2002, 1, 2), D(2008, 1, 1), D(2028, 1, 1),
                    apply_end=D(2026, 12, 30))]
    rep = attempts_report([FLY, GROUND], _fly_cycles() + ground, p, TODAY)
    fly, gr = rep.entries
    assert fly.count == 0 and "CPSS" in fly.blocked
    assert gr.count == 1
    assert rep.flying_count == 0 and "flying attempts are 0" in rep.cpss_note


def test_flying_timeline_combines_entries():
    other = EntryRule("demo-flying-2", "Demo Flying 2", flying=True, qualification="graduate")
    extra = [Cycle("demo-flying-2", "F2 2027", D(2003, 1, 2), D(2007, 1, 1), D(2027, 7, 1),
                   apply_end=D(2027, 2, 1), flying=True)]
    p = Profile(dob=D(2005, 3, 15), gender="male", qualifications=frozenset({"graduate"}))
    rep = attempts_report([FLY, other], _fly_cycles() + extra, p, TODAY)
    assert rep.flying_count == 4
    assert rep.flying[0].cycle.label == "F2 2027"  # sorted by course start


def test_marital_and_qualification_rules():
    cyc = [Cycle("demo-12th", "S 2027", D(2008, 1, 2), D(2010, 7, 1), D(2028, 1, 1),
                 apply_end=D(2027, 1, 31))]
    p = Profile(dob=D(2009, 1, 1), gender="male", qualifications=frozenset({"12th_pcm"}))
    assert attempts_for_entry(SCHOOL, cyc, p, TODAY).count == 1
    married = Profile(dob=D(2009, 1, 1), gender="male", married=True, qualifications=frozenset({"12th_pcm"}))
    assert attempts_for_entry(SCHOOL, cyc, married, TODAY).blocked == "unmarried candidates only"
    no_pcm = Profile(dob=D(2009, 1, 1), gender="male")
    assert attempts_for_entry(SCHOOL, cyc, no_pcm, TODAY).count == 0
