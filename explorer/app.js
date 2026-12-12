// Vardi Explorer UI. Everything runs in this tab: the profile is never stored or sent.
import { attemptsReport, findEligible, fmtDate } from "./logic.js";

const QUAL_LABELS = {
  "10th": "Class 10",
  "12th": "Class 12",
  "12th_pcm": "Class 12 with Physics, Chemistry and Maths",
  graduate: "Graduate (any degree)",
  btech: "B.E. / B.Tech",
  llb: "LLB",
  ncc_c: "NCC 'C' certificate",
  cpl: "Commercial Pilot Licence (CPL)",
  jee_main: "Appeared in JEE Main",
};
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SVG_NS = "http://www.w3.org/2000/svg";

const $ = (sel) => document.querySelector(sel);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}

function svg(tag, attrs = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  if (text != null) node.textContent = text;
  return node;
}

function localToday() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const fmtMonth = (iso) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
const qualLabel = (q) => QUAL_LABELS[q] || q;

function whenText(a) {
  const c = a.cycle;
  return `${c.label} (course ${fmtMonth(c.course_start)})${c.projected ? " — estimate" : ""}`;
}

function citationLink(rule) {
  const c = rule.citation;
  if (!c || !c.url) return document.createTextNode("");
  const a = el("a", { href: c.url, rel: "noopener noreferrer", target: "_blank" }, `official notification, p.${c.page}`);
  return el("span", { class: "muted" }, " · ", a);
}

// ---------- data ----------

async function loadJson(path) {
  const res = await fetch(path, { cache: "no-cache" });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json();
}

async function loadCatalogue() {
  const [entries, cycles] = await Promise.all([loadJson("data/entries.json"), loadJson("data/cycles.json")]);
  return { rules: entries.entries, cycles: cycles.cycles, generated: entries.generated };
}

// ---------- form ----------

function fillQualifications(rules) {
  const ids = new Set(Object.keys(QUAL_LABELS));
  for (const r of rules) if (r.qualification) ids.add(r.qualification);
  const box = $("#quals");
  const expectSel = document.querySelector("select[name=expect_q]");
  for (const id of ids) {
    box.append(el("label", {}, el("input", { type: "checkbox", name: "qual", value: id }), qualLabel(id)));
    expectSel.append(el("option", { value: id }, qualLabel(id)));
  }
}

function readProfile(form, today) {
  const f = new FormData(form);
  const dob = f.get("dob");
  if (!dob || dob < "1980-01-01" || dob > today) throw new Error("Please enter a valid date of birth.");
  const expected = {};
  const q = f.get("expect_q");
  const on = f.get("expect_on");
  if (q && !on) throw new Error("Please add the expected completion month.");
  if (q && on) expected[q] = `${on}-01`;
  return {
    dob,
    gender: f.get("gender"),
    married: f.get("married") === "on",
    qualifications: f.getAll("qual"),
    expected,
    cpss: f.get("cpss"),
  };
}

// ---------- results ----------

function renderBuckets(res) {
  const box = $("#buckets");
  box.replaceChildren();
  const section = (title, items, line) => {
    if (!items.length) return;
    const ul = el("ul", { class: "plain" });
    for (const e of items) ul.append(el("li", {}, line(e), citationLink(e.rule)));
    box.append(el("div", { class: "bucket" }, el("h3", {}, title), ul));
  };
  section("Apply now", res.applyNow,
    (e) => `${e.rule.name}: ${e.attempts[0].cycle.label}, last date ${fmtDate(e.attempts[0].cycle.apply_end)}`);
  section("Next cycle within a year", res.upcoming, (e) => `${e.rule.name}: ${whenText(e.attempts[0])}`);
  section("Later", res.future, (e) => `${e.rule.name}: from ${whenText(e.attempts[0])}`);
  if (!res.applyNow.length && !res.upcoming.length && !res.future.length) {
    box.append(el("p", {}, "No entry in the catalogue fits your profile right now."));
  }
  if (res.discover.length) {
    const ul = el("ul", { class: "plain" });
    for (const e of res.discover) ul.append(el("li", {}, e.rule.pitch ? `${e.rule.name}: ${e.rule.pitch}` : e.rule.name));
    box.append(el("div", { class: "bucket" }, el("h3", {}, "Have you heard of these?"), ul));
  }
  if (res.notEligible.length) {
    const ul = el("ul", { class: "plain" });
    for (const [rule, why] of res.notEligible) ul.append(el("li", {}, `${rule.name}: ${why}`));
    box.append(el("details", {}, el("summary", {}, `Not eligible (${res.notEligible.length})`), ul));
  }
}

function renderAttempts(rep) {
  const ul = $("#attempts");
  ul.replaceChildren();
  const sorted = [...rep.entries].sort((a, b) =>
    b.attempts.length - a.attempts.length || (a.rule.name < b.rule.name ? -1 : a.rule.name > b.rule.name ? 1 : 0));
  for (const e of sorted) {
    let text;
    if (e.blocked) text = `${e.rule.name}: 0 (${e.blocked})`;
    else if (!e.attempts.length) text = `${e.rule.name}: 0`;
    else text = `${e.rule.name}: ${e.attempts.length} — last: ${whenText(e.attempts[e.attempts.length - 1])}`;
    ul.append(el("li", {}, text));
  }
  const hasFlying = rep.entries.some((e) => e.rule.flying);
  const last = rep.flying.length ? ` — last: ${whenText(rep.flying[rep.flying.length - 1])}` : "";
  $("#flying-total").textContent = hasFlying ? `Flying, all entries combined: ${rep.flying.length}${last}` : "";
  $("#cpss-note").textContent = rep.cpssNote || "";
}

// ---------- timeline (inline SVG) ----------

const LAYOUT = { width: 760, labelW: 190, rowH: 34, top: 28, bottom: 30, right: 16 };

function timelineRows(rep) {
  const rows = rep.entries
    .filter((e) => e.attempts.length)
    .sort((a, b) => (a.attempts[0].cycle.course_start < b.attempts[0].cycle.course_start ? -1 : 1))
    .map((e) => ({ label: e.rule.name, attempts: e.attempts, lane: false }));
  if (rep.flying.length) rows.push({ label: "Flying (all entries)", attempts: rep.flying, lane: true });
  return rows;
}

function renderTimeline(rep, today) {
  const box = $("#timeline");
  box.replaceChildren();
  const tbody = $("#timeline-table tbody");
  tbody.replaceChildren();
  const rows = timelineRows(rep);
  if (!rows.length) {
    box.append(el("p", { class: "muted" }, "No attempts to show."));
    return;
  }
  const dates = rows.flatMap((r) => r.attempts.map((a) => a.cycle.course_start)).concat([today]).sort();
  const t0 = Date.UTC(Number(dates[0].slice(0, 4)), 0, 1);
  const t1 = Date.UTC(Number(dates[dates.length - 1].slice(0, 4)) + 1, 0, 1);
  const { width, labelW, rowH, top, bottom, right } = LAYOUT;
  const height = top + rows.length * rowH + bottom;
  const x = (iso) => labelW + ((Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) - t0) / (t1 - t0)) * (width - labelW - right);

  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": "Timeline of your remaining attempts by entry; the table below has the same data" });

  // year gridlines and ticks
  for (let y = new Date(t0).getUTCFullYear(); y <= new Date(t1).getUTCFullYear(); y++) {
    const gx = x(`${y}-01-01`);
    root.append(svg("line", { class: "grid", x1: gx, x2: gx, y1: top - 6, y2: height - bottom }));
    root.append(svg("text", { class: "tick", x: gx, y: height - bottom + 18, "text-anchor": "middle" }, y));
  }
  root.append(svg("line", { class: "axis", x1: labelW, x2: width - right, y1: height - bottom, y2: height - bottom }));

  // today marker
  const tx = x(today);
  root.append(svg("line", { class: "today", x1: tx, x2: tx, y1: top - 10, y2: height - bottom }));
  root.append(svg("text", { class: "today-label", x: tx, y: top - 14, "text-anchor": "middle" }, "Today"));

  rows.forEach((row, i) => {
    const cy = top + i * rowH + rowH / 2;
    if (row.lane) {
      root.append(svg("line", { class: "axis", x1: 0, x2: width - right, y1: cy - rowH / 2, y2: cy - rowH / 2 }));
    }
    const name = row.label.length > 28 ? row.label.slice(0, 27) + "…" : row.label;
    const label = svg("text", { class: row.lane ? "lane-label" : "row-label", x: 0, y: cy + 4 }, name);
    label.append(svg("title", {}, row.label));
    root.append(label);
    for (const a of row.attempts) {
      const c = a.cycle;
      const cx = x(c.course_start);
      const hit = svg("circle", { class: "hit", cx, cy, r: 12, tabindex: 0,
        "aria-label": `${row.label}: ${c.label}, course starts ${fmtDate(c.course_start)}${c.projected ? ", estimate" : ""}` });
      const dot = svg("circle", { class: `dot ${c.projected ? "estimate" : "known"}`, cx, cy, r: 5 });
      const show = () => showTooltip(box, hit, row.label, a);
      hit.addEventListener("pointerenter", show);
      hit.addEventListener("focus", show);
      hit.addEventListener("pointerleave", hideTooltip);
      hit.addEventListener("blur", hideTooltip);
      root.append(hit, dot);
      tbody.append(el("tr", {}, el("td", {}, row.label), el("td", {}, c.label), el("td", {}, fmtDate(c.course_start)),
        el("td", {}, c.apply_end ? fmtDate(c.apply_end) : "–"), el("td", {}, a.note || "")));
    }
  });
  box.append(root);
}

let tooltip;
function showTooltip(box, target, rowLabel, attempt) {
  const c = attempt.cycle;
  tooltip ??= el("div", { class: "tooltip", role: "status" });
  tooltip.replaceChildren(
    el("strong", {}, `Course ${fmtDate(c.course_start)}`),
    el("span", {}, `${rowLabel} · ${c.label}`),
    el("span", {}, c.apply_end ? `Apply by ${fmtDate(c.apply_end)}` : "Application dates not known"),
  );
  if (attempt.note) tooltip.append(el("span", {}, attempt.note));
  box.append(tooltip);
  const b = box.getBoundingClientRect();
  const r = target.getBoundingClientRect();
  const left = Math.min(r.left - b.left + box.scrollLeft + 16, box.scrollWidth - 270);
  tooltip.style.left = `${Math.max(0, left)}px`;
  tooltip.style.top = `${r.top - b.top + 22}px`;
}

function hideTooltip() {
  tooltip?.remove();
}

// ---------- start ----------

async function main() {
  const status = $("#catalogue-status");
  const form = $("#profile");
  let cat;
  try {
    cat = await loadCatalogue();
  } catch (err) {
    status.hidden = false;
    status.textContent = `Could not load the rules (${err.message}). Please try again later.`;
    form.hidden = true;
    return;
  }
  $("#generated").textContent = cat.generated ? fmtDate(cat.generated) : "–";
  if (!cat.rules.length) {
    status.hidden = false;
    status.textContent = "The rules catalogue is still being checked against official notifications. "
      + "Every rule must cite an official PDF before it is shown here. Please check back soon.";
    form.hidden = true;
    return;
  }
  fillQualifications(cat.rules);
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const today = localToday();
    let p;
    try {
      p = readProfile(form, today);
    } catch (err) {
      $("#form-error").textContent = err.message;
      return;
    }
    $("#form-error").textContent = "";
    renderBuckets(findEligible(cat.rules, cat.cycles, p, today));
    const rep = attemptsReport(cat.rules, cat.cycles, p, today);
    renderAttempts(rep);
    renderTimeline(rep, today);
    $("#results").hidden = false;
  });
}

main();
