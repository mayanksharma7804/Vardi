"""Projection backtest: predict each known cycle from the ones before it.

For every entry with enough history, cycle N is predicted with ``project_cycles``
from cycles 1..N-1 (the period comes from the last two), exactly as the explorer and
the bot would have done before cycle N was notified. The prediction is compared with
the official cycle: exact-match rate and mean absolute error in days, per field.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from vardi.catalog.attempts import Cycle, project_cycles
from vardi.eval.metrics import md_table, pct

FIELDS = ("dob_min", "dob_max", "course_start", "apply_end")


@dataclass(frozen=True)
class Prediction:
    entry: str
    actual: str  # label of the official cycle
    history: int  # cycles the prediction was made from
    errors: dict[str, int]  # field -> predicted minus actual, in days (only fields both sides have)


def backtest(known: list[Cycle], *, min_history: int = 2) -> list[Prediction]:
    by_entry: dict[str, list[Cycle]] = defaultdict(list)
    for c in known:
        if not c.projected:
            by_entry[c.entry].append(c)
    out = []
    for entry, cycles in sorted(by_entry.items()):
        cycles.sort(key=lambda c: c.course_start)
        for i in range(min_history, len(cycles)):
            actual = cycles[i]
            proj = project_cycles(cycles[:i], until=actual.course_start + timedelta(days=800))
            nxt = next((c for c in proj if c.projected), None)
            if nxt is None:
                continue
            errs = {}
            for f in FIELDS:
                a, p = getattr(actual, f), getattr(nxt, f)
                if a is not None and p is not None:
                    errs[f] = (p - a).days
            out.append(Prediction(entry, actual.label, i, errs))
    return out


@dataclass
class ProjectionReport:
    predictions: list[Prediction]
    min_history: int = 2
    by_field: dict[str, tuple[int, int, float]] = field(default_factory=dict)  # n, exact, mean |days|

    def __post_init__(self) -> None:
        for f in FIELDS:
            errs = [p.errors[f] for p in self.predictions if f in p.errors]
            if errs:
                self.by_field[f] = (len(errs), sum(e == 0 for e in errs), sum(abs(e) for e in errs) / len(errs))

    def markdown(self) -> str:
        head = (f"### Projection backtest ({len(self.predictions)} predictions, "
                f"each from at least {self.min_history} earlier cycles)")
        if not self.predictions:
            return head + "\n\nNot enough cited cycles yet: an entry needs at least " \
                          f"{self.min_history + 1} official cycles in config/entries.yaml."
        table = md_table(["Field", "Predictions", "Exact match", "Mean error (days)"],
                         [[f, n, pct(ex / n), f"{mae:.1f}"] for f, (n, ex, mae) in self.by_field.items()])
        misses = [p for p in self.predictions if any(p.errors.values())]
        lines = [head, "", table]
        if misses:
            lines += ["", "Predictions that were off:"]
            lines += [f"- {p.entry} → {p.actual}: " + ", ".join(f"{k} {v:+d}d" for k, v in p.errors.items() if v)
                      for p in misses]
        return "\n".join(lines)


def evaluate_projection(known: list[Cycle], *, min_history: int = 2) -> ProjectionReport:
    return ProjectionReport(backtest(known, min_history=min_history), min_history)
