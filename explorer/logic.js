// Eligibility and attempts, computed in the browser. A line-by-line port of
// src/vardi/catalog/attempts.py and eligibility.py; tests/test_explorer_parity.py
// runs both on the same profiles and fails if they ever disagree.
// Dates are ISO strings ("2027-01-31"), which compare correctly as strings.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const UPCOMING_WINDOW_DAYS = 365;
const MAX_DATE = "9999-12-31";

export function fmtDate(iso) {
  const [y, m, d] = iso.split("-");
  return `${d} ${MONTHS[Number(m) - 1]} ${y}`;
}

function daysBetween(fromIso, toIso) {
  const ms = Date.UTC(...isoParts(toIso)) - Date.UTC(...isoParts(fromIso));
  return Math.round(ms / 86400000);
}

function isoParts(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return [y, m - 1, d];
}

function sortedBy(list, key) {
  // stable, like Python's sorted()
  return list.map((v, i) => [key(v), i, v])
    .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1]))
    .map((t) => t[2]);
}

function qualifiedBy(rule, p, cycle) {
  const q = rule.qualification;
  if (q == null || p.qualifications.includes(q)) return [true, ""];
  if (q in p.expected) {
    const done = p.expected[q];
    if (done <= cycle.course_start && rule.final_year_allowed) {
      return [true, `needs ${q} completed by ${fmtDate(cycle.course_start)}`];
    }
  }
  return [false, ""];
}

export function attemptsForEntry(rule, cycles, p, today) {
  if (!rule.genders.includes(p.gender)) return { rule, attempts: [], blocked: "not open to your gender" };
  if (rule.unmarried_only && p.married) return { rule, attempts: [], blocked: "unmarried candidates only" };
  if (rule.flying && p.cpss === "failed") {
    return { rule, attempts: [], blocked: "CPSS not cleared (flying branch closed)" };
  }
  const out = [];
  for (const c of sortedBy(cycles, (c) => c.course_start)) {
    if (c.entry !== rule.id) continue;
    if (c.apply_end != null && c.apply_end < today) continue; // application already closed
    if (c.apply_end == null && c.course_start <= today) continue;
    if (!(c.dob_min <= p.dob && p.dob <= c.dob_max)) continue;
    let [ok, note] = qualifiedBy(rule, p, c);
    if (!ok) continue;
    if (c.projected) note = (note ? note + "; " : "") + "estimate";
    out.push({ cycle: c, note });
  }
  return { rule, attempts: out, blocked: null };
}

const CPSS_NOTES = {
  failed: "CPSS not cleared: flying attempts are 0. Ground and technical branches are still shown.",
  cleared: "CPSS cleared: flying attempts are limited only by age and qualification.",
  not_taken: "CPSS is reported to be a once-in-a-lifetime test; confirm from an official source.",
};

export function attemptsReport(rules, cycles, p, today) {
  const entries = rules.map((r) => attemptsForEntry(r, cycles, p, today));
  const flying = sortedBy(entries.filter((e) => e.rule.flying).flatMap((e) => e.attempts),
    (a) => a.cycle.course_start);
  const cpssNote = rules.some((r) => r.flying) ? CPSS_NOTES[p.cpss] : null;
  return { entries, flying, cpssNote };
}

function isOpen(c, today) {
  if (c.projected || c.apply_end == null || c.apply_end < today) return false;
  return c.apply_start == null || c.apply_start <= today;
}

export function findEligible(rules, cycles, p, today) {
  const res = { applyNow: [], upcoming: [], future: [], notEligible: [] };
  for (const rule of rules) {
    const ea = attemptsForEntry(rule, cycles, p, today);
    if (ea.blocked) { res.notEligible.push([rule, ea.blocked]); continue; }
    if (!ea.attempts.length) {
      res.notEligible.push([rule, "no upcoming cycle fits your age or qualification"]);
      continue;
    }
    const first = ea.attempts[0].cycle;
    // Compare on the application side: courses start long after applications close.
    const applyBy = first.apply_end ?? first.course_start;
    if (isOpen(first, today)) res.applyNow.push(ea);
    else if (daysBetween(today, applyBy) <= UPCOMING_WINDOW_DAYS) res.upcoming.push(ea);
    else res.future.push(ea);
  }
  res.applyNow = sortedBy(res.applyNow, (e) => e.attempts[0].cycle.apply_end ?? MAX_DATE);
  res.upcoming = sortedBy(res.upcoming, (e) => e.attempts[0].cycle.apply_end ?? e.attempts[0].cycle.course_start);
  res.future = sortedBy(res.future, (e) => e.attempts[0].cycle.course_start);
  res.discover = [...res.applyNow, ...res.upcoming, ...res.future].filter((e) => e.rule.lesser_known);
  return res;
}
