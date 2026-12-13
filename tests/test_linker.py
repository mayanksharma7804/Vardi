import pytest

from vardi.exams.linker import link


@pytest.mark.parametrize(
    "title,key",
    [
        ("AFCAT 01/2027 Notification", "afcat-2027-1"),
        ("Corrigendum: extension of last date for AFCAT 01/2027", "afcat-2027-1"),
        ("AFCAT 02/2026 Result", "afcat-2026-2"),
        ("Merit list AFCAT 2/26", "afcat-2026-2"),
        ("Agniveervayu Intake 01/2027 answer key", "agniveervayu-2027-1"),
        ("Combined Defence Services Examination (I), 2027", "cds-2027-1"),
        ("Marks of Recommended Candidates: CDS (II) 2025", "cds-2025-2"),
        ("Final Result: CDS II 2025", "cds-2025-2"),
        ("NDA & NA Examination (II) 2026 written result", "nda-2026-2"),
        ("National Defence Academy 2026 (I) admit card", "nda-2026-1"),
        ("Merit list TGC-144 (Jan 2027 course)", "tgc-144"),
        ("TGC 145 notification", "tgc-145"),
        ("SSB interview dates for TES-55", "tes-55"),
        ("10+2 Technical Entry Scheme (TES-57) notification", "tes-57"),
        ("SSC Tech-67 merit list", "ssc-tech-67"),
        ("SSCW (Tech)-38 notification", "ssc-tech-38"),
        ("Online application window for 10+2 B.Tech Cadet entry for Jan 27 course is extended upto 29 Jun 26",
         "navy-btech-2027-jan"),
        ("Online application window for SSC (various entries) Jan 27 Course is live", "navy-ssc-2027-jan"),
        ("Online application for AVR (SSR), AVR (MR) and SSR (Med) for INET 26 is live", "navy-agniveer"),
        ("Recruitment of Constable (GD) 2027", "ssc-gd-2027"),
    ],
)
def test_link(title, key):
    lk = link(title)
    assert lk is not None and lk.key == key


def test_unknown_title():
    assert link("Photo gallery of passing out parade") is None


def test_family_without_cycle_still_links():
    lk = link("AFCAT notification")
    assert lk.family == "afcat" and lk.cycle is None and lk.key == "afcat"


def test_roll_pattern_per_family(tmp_path):
    import pytest

    from vardi.exams.linker import load_families, roll_pattern_for

    cfg = tmp_path / "exams.yaml"
    cfg.write_text('families:\n  - id: cds\n    aliases: ["CDS"]\n    cycle: roman\n    roll_pattern: "\\\\d{7}"\n'
                   '  - id: afcat\n    aliases: ["AFCAT"]\n    cycle: slash\n', encoding="utf-8")
    assert roll_pattern_for("cds", path=cfg) == r"\d{7}"
    assert roll_pattern_for("afcat", path=cfg) is None
    assert roll_pattern_for(None, path=cfg) is None and roll_pattern_for("nope", path=cfg) is None
    bad = tmp_path / "bad.yaml"
    bad.write_text('families:\n  - id: cds\n    aliases: ["CDS"]\n    cycle: roman\n    roll_pattern: "(\\\\d"\n',
                   encoding="utf-8")
    with pytest.raises(ValueError, match="cds: roll_pattern"):
        load_families(bad)
    assert roll_pattern_for("cds") is None  # the shipped config sets none yet
