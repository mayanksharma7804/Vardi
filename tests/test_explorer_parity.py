"""The explorer's JavaScript must give exactly the same answers as the Python engine."""

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest
import yaml

from vardi.catalog.attempts import CpssStatus, Profile, attempts_report
from vardi.catalog.eligibility import find_eligible
from vardi.catalog.entries import CatalogueFile, build
from vardi.catalog.export import write_export

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
TODAY = date(2026, 12, 13)
HOSTS = {"official_hosts": frozenset({"afcat.cdac.in", "joinindiannavy.gov.in", "joinindianarmy.nic.in"})}
CIT = {"url": "https://afcat.cdac.in/test.pdf", "page": 1}

# Synthetic entries and cycles (not real rules), chosen to hit every branch.
CATALOGUE = {
    "entries": [
        {"id": "fly", "name": "Flying", "service": "airforce", "flying": True, "unmarried_only": True,
         "qualification": "graduate", "citation": CIT},
        {"id": "ground", "name": "Ground", "service": "airforce", "qualification": "graduate", "citation": CIT},
        {"id": "school", "name": "School entry", "service": "navy", "genders": ["male"], "unmarried_only": True,
         "qualification": "12th_pcm", "lesser_known": True, "pitch": "No written exam", "citation": CIT},
        {"id": "law", "name": "Law entry", "service": "army", "qualification": "llb",
         "final_year_allowed": False, "citation": CIT},
        {"id": "women", "name": "Women only", "service": "army", "genders": ["female"], "citation": CIT},
        # boundary cases: closes today, 365 vs 366 days away, no last date and course today/tomorrow
        {"id": "edge-today", "name": "Edge today", "service": "army", "citation": CIT},
        {"id": "edge-365", "name": "Edge 365", "service": "army", "citation": CIT},
        {"id": "edge-366", "name": "Edge 366", "service": "army", "citation": CIT},
        {"id": "edge-course-today", "name": "Edge course today", "service": "navy", "citation": CIT},
        {"id": "edge-course-tomorrow", "name": "Edge course tomorrow", "service": "navy", "citation": CIT},
    ],
    "cycles": [
        {"entry": "fly", "label": "F 01/2026", "dob_min": "2002-01-02", "dob_max": "2006-01-01",
         "course_start": "2027-01-01", "apply_end": "2025-12-30", "citation": CIT},
        {"entry": "fly", "label": "F 02/2026", "dob_min": "2002-07-02", "dob_max": "2006-07-01",
         "course_start": "2027-07-01", "apply_start": "2026-12-01", "apply_end": "2026-12-30", "citation": CIT},
        {"entry": "ground", "label": "G 02/2026", "dob_min": "2000-07-02", "dob_max": "2006-07-01",
         "course_start": "2027-07-01", "apply_start": "2026-12-20", "apply_end": "2027-01-10", "citation": CIT},
        {"entry": "school", "label": "S Jul 2027", "dob_min": "2007-01-02", "dob_max": "2009-07-01",
         "course_start": "2027-07-01", "apply_end": "2027-02-01", "citation": CIT},
        {"entry": "law", "label": "L 2027", "dob_min": "1999-01-02", "dob_max": "2006-01-01",
         "course_start": "2027-10-01", "apply_end": "2027-04-01", "citation": CIT},
        {"entry": "women", "label": "W 2027", "dob_min": "2000-01-02", "dob_max": "2007-01-01",
         "course_start": "2028-04-01", "apply_end": "2027-12-31", "citation": CIT},
        {"entry": "edge-today", "label": "ET", "dob_min": "1995-01-01", "dob_max": "2012-01-01",
         "course_start": "2027-06-01", "apply_start": "2026-12-01", "apply_end": "2026-12-13", "citation": CIT},
        {"entry": "edge-365", "label": "E365", "dob_min": "1995-01-01", "dob_max": "2012-01-01",
         "course_start": "2028-06-01", "apply_start": "2027-11-01", "apply_end": "2027-12-13", "citation": CIT},
        {"entry": "edge-366", "label": "E366", "dob_min": "1995-01-01", "dob_max": "2012-01-01",
         "course_start": "2028-06-01", "apply_start": "2027-11-01", "apply_end": "2027-12-14", "citation": CIT},
        {"entry": "edge-course-today", "label": "ECT", "dob_min": "1995-01-01", "dob_max": "2012-01-01",
         "course_start": "2026-12-13", "citation": CIT},
        {"entry": "edge-course-tomorrow", "label": "ECM", "dob_min": "1995-01-01", "dob_max": "2012-01-01",
         "course_start": "2026-12-14", "citation": CIT},
    ],
}
PROFILES = [
    {"dob": "2004-05-01", "gender": "male", "married": False, "qualifications": ["graduate", "12th_pcm"],
     "expected": {}, "cpss": "not_taken"},
    {"dob": "2004-05-01", "gender": "male", "married": True, "qualifications": ["graduate"],
     "expected": {}, "cpss": "cleared"},
    {"dob": "2003-02-10", "gender": "female", "married": False, "qualifications": ["12th_pcm"],
     "expected": {"graduate": "2027-06-01", "llb": "2027-05-01"}, "cpss": "failed"},
    {"dob": "2008-03-15", "gender": "male", "married": False, "qualifications": ["12th_pcm"],
     "expected": {"graduate": "2030-06-01"}, "cpss": "not_taken"},
    {"dob": "2011-01-01", "gender": "female", "married": False, "qualifications": [],
     "expected": {}, "cpss": "not_taken"},
    {"dob": "2002-07-02", "gender": "female", "married": False, "qualifications": ["graduate", "llb"],
     "expected": {}, "cpss": "not_taken"},  # exactly on a window edge
    {"dob": "2006-07-01", "gender": "male", "married": False, "qualifications": [],
     "expected": {"graduate": "2027-07-01"}, "cpss": "not_taken"},  # degree done on course start day
]


def _python_results(cat: CatalogueFile) -> list[dict]:
    rules, cycles = build(cat, TODAY)
    out = []
    for raw in PROFILES:
        p = Profile(dob=date.fromisoformat(raw["dob"]), gender=raw["gender"], married=raw["married"],
                    qualifications=frozenset(raw["qualifications"]),
                    expected={k: date.fromisoformat(v) for k, v in raw["expected"].items()},
                    cpss=CpssStatus(raw["cpss"]))
        res, rep = find_eligible(rules, cycles, p, TODAY), attempts_report(rules, cycles, p, TODAY)
        out.append({
            "apply_now": [e.rule.entry for e in res.apply_now],
            "upcoming": [e.rule.entry for e in res.upcoming],
            "future": [e.rule.entry for e in res.future],
            "discover": [e.rule.entry for e in res.discover],
            "not_eligible": [[r.entry, why] for r, why in res.not_eligible],
            "attempts": {e.rule.entry: [[a.cycle.label, a.note] for a in e.attempts] for e in rep.entries},
            "blocked": {e.rule.entry: e.blocked for e in rep.entries},
            "flying": [a.cycle.label for a in rep.flying],
            "cpss_note": rep.cpss_note,
        })
    return out


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_javascript_matches_python(tmp_path):
    cat = CatalogueFile.model_validate(yaml.safe_load(json.dumps(CATALOGUE)), context=HOSTS)
    write_export(cat, tmp_path / "data", TODAY)
    (tmp_path / "profiles.json").write_text(json.dumps(PROFILES), encoding="utf-8")
    run = subprocess.run(
        [NODE, str(ROOT / "tests" / "explorer_parity.mjs"), str(ROOT / "explorer" / "logic.js"),
         str(tmp_path / "data"), str(tmp_path / "profiles.json"), TODAY.isoformat()],
        capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    js = json.loads(run.stdout)
    py = _python_results(cat)
    for i, (a, b) in enumerate(zip(py, js, strict=True)):
        assert a == b, f"profile {i} differs"
    # the profiles really exercise the engine (not all empty)
    assert any(r["apply_now"] for r in py) and any(r["upcoming"] or r["future"] for r in py)
    assert any(r["blocked"]["fly"] for r in py) and any(r["discover"] for r in py)
    first = py[0]
    assert "edge-today" in first["apply_now"] and "edge-365" in first["upcoming"]
    assert "edge-366" in first["future"] and "edge-course-tomorrow" in first["upcoming"]
    assert first["attempts"]["edge-course-today"][0][0] != "ECT"  # course already started
