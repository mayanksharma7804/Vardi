// Runs explorer/logic.js on profiles and prints results as JSON (used by test_explorer_parity.py).
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [logicPath, dataDir, profilesPath, today] = process.argv.slice(2);
const { attemptsReport, findEligible } = await import(pathToFileURL(logicPath).href);
const rules = JSON.parse(readFileSync(`${dataDir}/entries.json`, "utf8")).entries;
const cycles = JSON.parse(readFileSync(`${dataDir}/cycles.json`, "utf8")).cycles;
const profiles = JSON.parse(readFileSync(profilesPath, "utf8"));

const ids = (list) => list.map((e) => e.rule.id);
const out = profiles.map((p) => {
  const res = findEligible(rules, cycles, p, today);
  const rep = attemptsReport(rules, cycles, p, today);
  return {
    apply_now: ids(res.applyNow), upcoming: ids(res.upcoming), future: ids(res.future),
    discover: ids(res.discover),
    not_eligible: res.notEligible.map(([r, why]) => [r.id, why]),
    attempts: Object.fromEntries(rep.entries.map((e) => [e.rule.id, e.attempts.map((a) => [a.cycle.label, a.note])])),
    blocked: Object.fromEntries(rep.entries.map((e) => [e.rule.id, e.blocked])),
    flying: rep.flying.map((a) => a.cycle.label),
    cpss_note: rep.cpssNote,
  };
});
process.stdout.write(JSON.stringify(out));
