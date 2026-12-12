"""`vardi eval`: run the evaluations that have labels and return one markdown report."""

from __future__ import annotations

from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LABELS_DIR = REPO / "eval" / "labels"
PARTS = ("titles", "fields", "lists", "projection")


def _shown(path: Path) -> str:
    """Repo-relative where possible, so a committed report carries no local paths."""
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return path.name


def _titles(root: Path) -> str:
    from vardi.eval.titles import evaluate_titles, load_titles

    path = root / "titles.csv"
    rows = load_titles(path) if path.exists() else []
    if not rows:
        return f"### Title classification\n\nNo labels yet ({path.name} is missing or empty)."
    return evaluate_titles(rows).markdown()


def _fields(root: Path, split: str | None, docs_dir: Path | None) -> str:
    from vardi.eval.fields import evaluate_fields, load_field_labels

    d = root / "fields"
    docs = load_field_labels(d, docs_dir=docs_dir) if d.is_dir() else []
    if not docs:
        return "### Field extraction\n\nNo labels yet (add one JSON per PDF in fields/)."
    return evaluate_fields(docs, split=split).markdown()


def _lists(root: Path, docs_dir: Path | None) -> str:
    from vardi.eval.lists import evaluate_lists, load_list_labels

    d = root / "lists"
    items = load_list_labels(d, docs_dir=docs_dir) if d.is_dir() else []
    if not items:
        return "### List extraction\n\nNo labels yet (add a JSON + CSV pair per list in lists/)."
    return evaluate_lists(items).markdown()


def _projection(catalogue: Path | None, today: date) -> str:
    from vardi.catalog.entries import load_catalogue
    from vardi.eval.projection import evaluate_projection

    try:
        _, cycles = load_catalogue(catalogue, today=today)
    except Exception as e:  # report it instead of losing the other sections
        return f"### Projection backtest\n\nThe catalogue could not be loaded: {str(e)[:300]}"
    return evaluate_projection([c for c in cycles if not c.projected]).markdown()


def run_eval(which: str = "all", *, labels: Path | None = None, split: str | None = "test",
             catalogue: Path | None = None, docs_dir: Path | None = None, today: date | None = None) -> str:
    """Markdown for the requested part(s). ``split`` applies to field labels (dev/test)."""
    if which != "all" and which not in PARTS:
        raise ValueError(f"unknown eval {which!r}; choose from {', '.join(PARTS)} or all")
    root = labels or LABELS_DIR
    today = today or date.today()
    parts = PARTS if which == "all" else (which,)
    out = [f"# Vardi evaluation ({today:%d %b %Y})",
           f"Labels: {_shown(root)}" + (f" · field split: {split}" if split and "fields" in parts else "")]
    for part in parts:
        if part == "titles":
            out.append(_titles(root))
        elif part == "fields":
            out.append(_fields(root, split, docs_dir))
        elif part == "lists":
            out.append(_lists(root, docs_dir))
        else:
            out.append(_projection(catalogue, today))
    return "\n\n".join(out) + "\n"
