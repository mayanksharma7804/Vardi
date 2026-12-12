"""Export the cited catalogue as static JSON for the explorer (GitHub Pages).

The explorer computes eligibility and attempts in the browser from these two files,
so a user's profile never leaves their device. Projected cycles carry no citation:
they are estimates, and the explorer labels them so.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from vardi.catalog.attempts import Cycle
from vardi.catalog.entries import CatalogueFile, build

SCHEMA_VERSION = 1


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def export_payload(cat: CatalogueFile, today: date) -> tuple[dict, dict]:
    rules, cycles = build(cat, today)
    by_id = {e.id: e for e in cat.entries}
    cited = {(c.entry, c.label): c.citation for c in cat.cycles}
    entries = {
        "schema": SCHEMA_VERSION,
        "generated": today.isoformat(),
        "entries": [{
            "id": r.entry, "name": r.name, "service": by_id[r.entry].service, "flying": r.flying,
            "genders": sorted(r.genders), "unmarried_only": r.unmarried_only,
            "qualification": r.qualification, "final_year_allowed": r.final_year_allowed,
            "lesser_known": r.lesser_known, "pitch": r.pitch,
            "citation": by_id[r.entry].citation.model_dump(exclude_none=True),
        } for r in rules],
    }

    def cycle_json(c: Cycle) -> dict:
        cit = None if c.projected else cited.get((c.entry, c.label))
        return {
            "entry": c.entry, "label": c.label, "dob_min": _iso(c.dob_min), "dob_max": _iso(c.dob_max),
            "course_start": _iso(c.course_start), "apply_start": _iso(c.apply_start),
            "apply_end": _iso(c.apply_end), "flying": c.flying, "projected": c.projected,
            "citation": cit.model_dump(exclude_none=True) if cit else None,
        }

    return entries, {"schema": SCHEMA_VERSION, "generated": today.isoformat(),
                     "cycles": [cycle_json(c) for c in cycles]}


def write_export(cat: CatalogueFile, out_dir: Path, today: date) -> tuple[Path, Path]:
    entries, cycles = export_payload(cat, today)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = (out_dir / "entries.json", out_dir / "cycles.json")
    for path, payload in zip(paths, (entries, cycles), strict=True):
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return paths
