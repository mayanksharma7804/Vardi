# Vardi — Project Plan
*Official-source defence recruitment alerts, results tracker, eligibility finder and attempts calculator. Unofficial and not affiliated with any government body.*

## 0. Context
Defence aspirants (AFCAT, CDS, NDA, SSB and others) face these problems:
- **Scattered information.** Recruitment information is spread across 10–15 official websites. None of them offers alerts or RSS.
- **Unreliable secondary sources.** Aggregator sites and Telegram channels are slow, full of ads, and sometimes fake or phishing.
- **Buried details.** Key details (last date, age window, fee, eligibility) are hidden in 30–40 page PDFs.
- **Missed corrigenda.** Notices like "last date extended" or "exam date changed" are often missed.
- **Unknown entries.** Many entries are barely known, e.g. Navy 10+2 B.Tech, TES, JAG and NCC Special Entry.
- **Attempt counting.** Nobody clearly tells an aspirant how many attempts they have left, especially for flying branch.

**Goal.** Build a **₹0** service that:
- Watches only official sources and attaches evidence from the PDF to every extracted field.
- Tracks results and merit/selection lists.
- Shows each user every entry they are eligible for, with their remaining attempts.
- Produces measured numbers (latency, accuracy, real users) that make it a strong portfolio and interview project.

**Decisions taken:**

| Decision | Choice |
|---|---|
| Name | **Vardi** |
| Budget | **₹0** (no paid APIs, no paid hosting) |
| Time | Full-time: about 4 weeks of build, then 3 weeks of live operation to collect data |
| Scope | Defence first. The catalogue engine is designed so non-defence exams can be added later. |

---

## 1. Name and positioning
- **Vardi** (वर्दी, "uniform") is the dream of every defence aspirant. The name alone does not say what the product does, so always pair it with a descriptor: *"Vardi — official defence recruitment alerts"*.
- **Telegram channel:** "Vardi Alerts — Defence Bharti (Unofficial)". The daily 9 PM digest is called **"SitRep"**.
- **Phase 4 (go live):** check that the Telegram bot handle (e.g. `@VardiAlertsBot`) and the GitHub repo name are available.
- **Avoid:**
  - "Sarkari", "Govt" or "Bharat" in the name.
  - Government logos or the State Emblem, whose misuse is restricted by the State Emblem of India Act, 2005.
  - Official scheme names such as Agniveer or Agnipath as the brand.
  - Names already used by official systems: Prahari (BSF app), Kavach, Agni, Netra, and anything named "Sainik …".

## 2. What changed from the original idea, and why

| # | Refinement | Reason |
|---|---|---|
| 1 | Dropped "Sarkari" from the name | The name must not imply a government service |
| 2 | Acknowledge competition (SarkariResult, FreeJobAlert, Testbook/Adda apps, Telegram channels, official *Employment News*) | Interviewers will ask "doesn't this exist?" Vardi's edge: official-only data, per-field evidence, corrigendum linking, fake-notice check, list search, attempts calculator, no ads |
| 3 | Defence-only MVP (~15 sources) | Domain expertise means better quality and a clearer story. Other categories come later from the same config |
| 4 | Public Telegram channel **and** bot | The channel broadcasts free with no per-user rate limits and is discoverable through search. The bot handles personalised features |
| 5 | **Baseline mode**: no alerts on a source's first crawl | Otherwise every old notice gets spammed on day one |
| 6 | **Abstain policy**: never show an uncertain date | Fields are shown only with high confidence plus evidence (page and snippet). Measured with a precision–coverage metric |
| 7 | Exam instances plus **versioned facts** | A corrigendum becomes a new fact version, so diffs, re-alerts and calendar updates happen automatically |
| 8 | **Outbox pattern** for alerts | Idempotent delivery: no duplicates and no lost alerts after a crash |
| 9 | Telegram reminders primary, ICS secondary | Google Calendar refreshes subscribed feeds slowly (often hours) |
| 10 | Result-day cache via Telegram `file_id` | Upload a PDF once and send it to thousands of users with zero server bandwidth |
| 11 | `/check` never fetches user-supplied URLs | Prevents SSRF |
| 12 | Host in an India region, strict TLS | Some .gov.in/.nic.in sites block foreign or datacenter IPs. Never use `verify=False` |
| 13 | Evaluation with a dev/test split, baselines and competitor latency | Honest, defensible numbers |
| 14 | ₹0 stack. The LLM is only an optional free-tier fallback, off by default | Budget constraint |
| 15 | **Results and lists as structured data**: written results, SSB call-ups, merit lists, marks of recommended candidates, cut-offs, final selection and joining lists | Enables roll-number search, "is my name in it?" alerts, and funnel and cut-off history |
| 16 | **Course entity** | A single academy course (e.g. AFA courses commencing June 2026) receives candidates from many entries (AFCAT, CDS, NCC, AE, SEC). IAF selection lists are course-wise |
| 17 | **Per-entry lifecycle with "what is public" flags** | Some entries never publish a public merit list. For example, per the user's experience, Navy 10+2 B.Tech and Navy SSC Tech send joining letters directly. The bot says so honestly |
| 18 | **Entry catalogue and eligibility finder** (~40+ entries, every rule cited to an official PDF) | Users discover entries they have never heard of |
| 19 | **Attempts calculator** based on each cycle's DOB window. Future cycles are projected and labelled "estimate". Flying attempts are counted separately and use CPSS status | The age reference date varies by cycle (sources for AFCAT disagree between "as on 1 Jan" and "1 Jul"), so rules cannot be hard-coded |
| 20 | Eligibility explorer as a client-side GitHub Pages site | ₹0, shareable, and the user's profile never leaves the browser |

## 3. Scope

**Document types tracked:**
- notification
- corrigendum/extension
- admit card
- answer key
- **written result** (roll numbers)
- **SSB call-up/schedule**
- **final result / merit list** (names, ranks)
- **marks of recommended candidates** (written, SSB and total marks)
- **cut-off marks**
- **final selection list / joining list** (course-wise, all entries)
- medical and other notices

**Entries (~40+).** Verify every rule against the latest official notification on days 13–14.

| Service | Entries |
|---|---|
| Army | NDA, CDS (IMA/OTA, men and women), TES, TGC, SSC Tech (M/W), NCC Special Entry, JAG, Agniveer (GD/Tech/Clerk/Tradesman), TA Officer, MNS/AFMS (via NEET, informational only) |
| Navy | NDA, CDS (INA), 10+2 B.Tech, SSC Executive (GS(X)/Pilot/Observer/ATC/Logistics/IT), SSC Tech (Engineering/Electrical/Naval Constructor), Education, Law, NAIS, NCC Special Entry, Agniveer SSR/MR |
| Air Force | NDA, CDS (AFA), AFCAT (Flying, Ground Duty Tech/Non-Tech, Meteorology), NCC Special Entry (Flying), Agniveervayu |
| Coast Guard | Assistant Commandant (GD/Pilot/Tech/Law), Navik GD/DB, Yantrik |
| CAPF | UPSC CAPF AC, SSC CPO (SI), SSC GD, direct recruitment by BSF/CRPF/ITBP/CISF/Sashastra Seema Bal/Assam Rifles |

**Later (out of MVP):**
- A non-defence catalogue (SSC, Railways, Banking, State PSC) using the same engine with new YAML.
- JavaScript- or CAPTCHA-heavy sites, using Playwright on the VM only.
- OCR of screenshots in `/check`.

**Sources.** Verify every URL in a browser in Phase 4. Some sites have changed domains.

| Source | What it gives | Domain (to verify) |
|---|---|---|
| UPSC | CDS, NDA, CAPF: notifications, written results, final results, marks of recommended candidates, cut-offs | upsc.gov.in |
| AFCAT | AFCAT and NCC (IAF): notifications, results, merit lists, "selected candidates to join AFA" lists | afcat.cdac.in |
| Agniveervayu | IAF Agniveer | agnipathvayu.cdac.in |
| Indian Army | TES, TGC, SSC Tech, JAG, NCC, Agniveer. Merit lists are under "Officers Selection → Merit Lists (Less UPSC/Departmental Entries)" | joinindianarmy.nic.in (a .gov.in variant has also been seen, so confirm) |
| Indian Navy | All Navy entries, plus any public SSB or selection lists | joinindiannavy.gov.in |
| Coast Guard | Navik, Yantrik, AC | joinindiancoastguard.cdac.in |
| Territorial Army | TA Officer | territorialarmy.in |
| SSC | GD, CPO | ssc.gov.in |
| CAPFs | BSF, CRPF, ITBP, CISF, Sashastra Seema Bal, Assam Rifles | each force's recruitment portal |
| Employment News | Weekly official cross-check, used to measure recall | employmentnews.gov.in |

The allowlist contains **exact hostnames**, never a whole parent domain such as `cdac.in`, which hosts many unrelated sites.

## 4. Architecture

```
config/{sources,entries,exams}.yaml ─► Scheduler (APScheduler, IST, jitter)
                       ▼
   Polite Fetcher: robots.txt, 1 req/host, ETag/If-Modified-Since, backoff, strict TLS, snapshots
                       ▼
   Parser registry: css-config │ custom │ generic-links fallback
                       ▼
   Normalizer ─► Differ (baseline mode) ─► Classifier (EN+HI, 12 document types)
                       ▼
   Document pipeline: download → SHA-256 → text/tables → OCR (scanned pages only)
          ├──► Field extractors + evidence ──► Versioned facts (dates, DOB windows, fee)
          └──► List extractor (tables → rows) ──► lists / list_rows (DOB column dropped)
                       ▼
   Linker: entry + cycle + course (advt no., "courses commencing …", fuzzy match)
                       ▼
   Engines: lifecycle tracker │ eligibility │ attempts (cycle projection) │ funnel & cut-off stats
                       ▼
   OUTBOX (idempotent) ◄── reminders │ roll-number matcher (/myroll)
        ▼               ▼                    ▼                   ▼
   Public channel   Bot DMs              ICS feed (FastAPI)   Admin chat + healthchecks
                    (/eligible /attempts
                     /find /status /check)
   GitHub Pages: Eligibility & Attempts Explorer (static; entries.json + cycles.json; runs client-side)
                       SQLite (WAL mode)
```

Three processes run under systemd on the VM:

| Process | Job |
|---|---|
| `vardi worker` | Scheduler, pipeline and outbox sender |
| `vardi bot` | aiogram long-polling |
| `vardi api` | FastAPI: ICS, stats and JSON export |

`cycles.json` is published to GitHub Pages daily for the explorer.

## 5. Key design

### 5.1 Fetch, parse, detect, classify

**Fetching**
- Poll each source every 10–15 minutes, with jitter.
- Send one request per host at a time, at least 5 seconds apart.
- Use conditional GET where the site supports it, and exponential backoff on errors.
- Set the User-Agent to `VardiBot/0.1 (+repo URL)`, with no personal email.
- Never use `verify=False`. If a site's certificate chain is broken, add the missing intermediate CA for that source only.

**Parsing**
- Most sites are handled by a CSS-selector config (container, row, title, link and date).
- Custom parser classes are written only where needed.
- A generic-links fallback catches PDF and notice links when the parser fails.
- A source is marked **degraded** when a parse returns 0 items or the item count drops by more than 50%. The system then saves an HTML snapshot, uses the fallback and alerts the admin.
- Golden tests run against saved HTML for each source.

**Change detection**
- The item key is the sha1 of the canonical URL: absolute, with fragments and session parameters stripped. If there is no URL, the key is the sha1 of the normalised title plus date.
- Title normalisation: NFKC, collapse whitespace, and remove "NEW!" badge text.
- The first crawl of a source is a baseline and sends no alerts.
- An item that disappears and reappears does not trigger an alert.
- A changed PDF hash at the same URL produces an "updated" event.

**Classification.** Rules plus an English and Hindi lexicon, applied in priority order:
1. corrigendum/extension (शुद्धिपत्र)
2. marks of recommended candidates
3. cut-off
4. final selection or joining list
5. final result, merit or select list
6. written result
7. SSB call-up or schedule
8. admit card (प्रवेश पत्र)
9. answer key (उत्तर कुंजी)
10. notification (विज्ञापन)
11. other

Classification is measured as macro-F1 on about 300 labelled titles.

### 5.2 PDF field extraction (rules-first, ₹0)

**Document pipeline**
1. Download the PDF, enforce a size cap and check the `%PDF` magic bytes.
2. Store it content-addressed at `data/docs/<sha256>.pdf`.
3. Extract per-page text with pypdfium2 or pdfplumber.
4. Treat pages with too little text as scanned and run Tesseract (`hin+eng`) on those pages only, recording the OCR confidence.
5. For bilingual PDFs, extract from the English pages and cross-check against the Hindi pages.

**Fields**
- Application start and end, fee last date and exam date.
- **DOB window per branch** ("born not earlier than … and not later than …", e.g. separate windows for flying and ground duty).
- Fee and total vacancies.

**Extraction method**
- Find anchor keywords, take a text window around them, then parse.
- The date parser is day-first and handles `05.01.2027`, `5th January 2027`, `05-Jan-27`, Hindi month names and Devanagari digits. It has more than 150 table-driven tests.
- Each extracted field stores its value, page, snippet, method and confidence.

**Sanity checks and abstention**
- Checks: open date < close date < exam date, dates fall in a plausible range, and the DOB window is consistent with the entry's known age band.
- Below the confidence threshold, the field is **not shown**.

**Optional LLM fallback (off by default)**
- Uses a free-tier API (e.g. Google Gemini's free tier, if available at build time; check terms and limits then).
- Only public PDF text is sent, never user data.
- Applies only to missing or low-confidence fields.
- An LLM answer is accepted only if both checks pass:
  - its evidence quote fuzzy-matches the PDF text (≥ 95);
  - the deterministic parser produces the same value from that quote.
- The evaluation decides whether the fallback stays.
- The adapter interface also allows a paid model (e.g. Claude Haiku 5.5) later, if budget ever exists.

### 5.3 Results and lists

**List extractor**
- pdfplumber table extraction plus a column mapper for each list kind. The mapper uses English and Hindi header synonyms.
- Each row captures:
  - S.No and roll number
  - name and rank/order
  - entry/branch, category and gender
  - written, SSB and total marks
  - page
- Scanned lists go through OCR and are marked "low confidence".

**Validators.** These checks are the accuracy guarantee:
- S.No values are continuous.
- Roll numbers match the exam's regex, since formats differ (e.g. UPSC).
- The parsed row count equals the total stated in the heading (e.g. "744 candidates"). On a mismatch the list is marked **partial** and search results carry a warning.
- There are no duplicate roll numbers within a list.

**Data minimisation.** UPSC marks PDFs include DOB. That column is **dropped at ingest**.

**Course entity**
- IAF merit and selection lists are course-wise ("courses commencing Jun 2026") and split by category: AFCAT M/F, AE, NCC, SEC.
- Each row keeps its entry.
- Final selection and joining lists are a separate list kind, because inclusion in a merit list does not guarantee admission.

**Lifecycle tracker**
- Each exam instance moves through stages: notification → exam → written result → SSB → merit list/final result → marks → final selection/joining list.
- Each stage is shown as one of:
  - **done**, with its date;
  - **expected**, based on the median gap in past cycles;
  - **"not published publicly"**.
- `/status afcat-2026-1` shows the timeline.

**`publishes:` flags per entry**
- Example: Navy 10+2 B.Tech and Navy SSC Tech are configured as `merit_list: false, jl: private_email`. This comes from the user's experience. Aggregator sites mention a "merit list", so confirm against the joinindiannavy.gov.in archive on day 13.
- The bot then says: "This entry does not publish a public merit list; joining letters go directly by email, so Vardi cannot track them."

**User-facing features**
- `/find <roll no>` (or name) returns, for example, "Your roll number is in the AFCAT 02/2025 merit list: rank 57, page 3", with the official PDF link. Lookups are rate-limited.
- `/myroll <exam> <roll no>` sends a personal DM when a list is published.
  - If the roll number is found, the bot congratulates the user.
  - If not, it says "not found in our parse; please check the official PDF yourself". The bot never states that the user definitely failed.
- **Funnel and cut-off history** (aggregate only):
  - How many cleared the written exam, how many were recommended, and how many reached the final selection list.
  - The total marks of the last recommended candidate per academy or category, computed from the marks PDFs.
  - Charted per cycle.
- **Archive value.** Some UPSC marks PDFs stay online for only about 30 days. Vardi keeps the original copy with its SHA-256, plus the aggregate statistics.

### 5.4 Entry catalogue and eligibility finder

**`config/entries.yaml`** is curated by hand. Each entry contains:
- org, service, commission type (PC/SSC), branch, and `flying: true/false`
- cycles per year, typical notification months and course start months
- **age rule**: minimum and maximum age as on a reference date (the course-commencement convention), with per-branch overrides (flying vs ground)
- gender and marital-status rules
- **qualification predicates**:
  - 10+2 PCM and percentage
  - whether JEE Main was taken
  - degree type, branch and percentage
  - whether final-year students may apply
  - LLB, NCC 'C' certificate grade, CPL
- selection pipeline: written exam, JEE-based shortlist or degree-marks shortlist → SSB → CPSS → medical
- `publishes` flags, plus `lesser_known: true` with a one-line pitch
- a **citation** for every rule: official PDF URL, page and SHA-256

**Self-maintaining rules.** When a new notification is extracted, its age and qualification facts are compared with the catalogue. A mismatch raises an admin alert, e.g. "Did the AFCAT age rule change?"

**`/eligible` flow** (in the bot and in the explorer)
- **Inputs:** DOB, gender, marital status, qualification with stream and percentage (optional), whether in final year, expected graduation date, NCC C certificate, CPL, JEE Main, CPSS status.
- **Output buckets:**
  1. **Apply now**: open notifications, with last dates.
  2. **Eligible, next cycle expected in <month>**.
  3. **Eligible in future**, e.g. after graduation.
- A **"Have you heard of these?"** section highlights lesser-known entries, e.g. "Navy 10+2 B.Tech: shortlisted on JEE Main rank, straight to SSB, no written exam".
- One tap subscribes the user to all suggested entries.

**Explorer (GitHub Pages)**
- Vanilla JS plus `entries.json` and `cycles.json`.
- The profile stays in the browser.
- The shareable link doubles as the main growth channel.

### 5.5 Attempts calculator

**Cycle DOB windows**
- For cycles that have been notified, the window comes from the official notification as an extracted fact with evidence.
- Future cycles are **projected**: the entry's pattern (a 6- or 12-month shift) is learned from the last 2–3 cycles. Projections are clearly labelled **"estimate"**.
- An estimate is replaced as soon as the real notification is extracted, and the projection error is logged.

**Counting attempts**
- Attempts for an entry = the future cycles that meet all of these:
  - the user's DOB falls inside the cycle's DOB window;
  - the qualification predicate is satisfiable by that cycle's deadline (using final-year status or expected graduation date);
  - gender and marital rules pass.
- **Output:** the number of attempts left, each attempt's cycle label and expected month, and the **last attempt** (e.g. "Last attempt: NDA 2 2027 (estimate)").

**Flying attempts, counted separately**
- Flying-capable entries: NDA (AF), CDS (AFA), AFCAT Flying and NCC Special Entry (Flying).
- Flying age windows are narrower than ground duty. For example, AFCAT flying is 20–24 (up to 26 with a DGCA CPL) while ground duty is 20–26. Always take the exact numbers from each notification.
- A combined **flying timeline** counts flying attempts across all these entries.
- **CPSS status input:**
  - "Not taken": attempts are counted normally.
  - "Cleared": attempts are counted normally, with a note.
  - "Failed": flying attempts = 0, and ground and technical options are still shown.
- Coaching sources say CPSS is a one-time test. The bot and README must say this should be confirmed from an official source.

**Note.** Exam attempts are limited by the age window. SSB attempts generally have no separate cap, but confirm each entry's rule from its notification.

**UI**
- `/attempts` in the bot returns a text table.
- The explorer shows a **timeline chart**: one bar per entry's eligibility, one dot per cycle, a separate flying lane, and a "today" marker.

### 5.6 Corrigenda, alerts, personalisation, ICS, `/check`, cache, admin

**Exam linking and corrigenda**
- An exam is identified by its family plus a cycle regex (`01/2027`, `CDS (I) 2027`, `TGC-145`, `Advt No.`), with a course regex ("courses commencing …").
- If neither matches, rapidfuzz matches against the same source's items from the last 120 days.
- Facts are versioned. A corrigendum triggers a diff, an alert (e.g. "Last date: 30 Dec → 06 Jan"), an ICS SEQUENCE increment and rescheduled reminders.

**Alert examples** (values are illustrative):
```
🟢 NEW NOTIFICATION · Air Force — AFCAT 01/2027
📅 Apply: 01 Dec → 30 Dec 2026  [p.2 "…registration will close on 30 Dec 2026"]
🎂 DOB (Flying): 02 Jan 2004 – 01 Jan 2008  [p.4]
🔗 Official PDF · 🔐 SHA-256 3f9a…c21e · /doc 412
⚠️ Vardi is unofficial. Always verify with the official PDF.

📋 FINAL MERIT LIST · AFA courses commencing Jun 2026
744 names: AFCAT M 380 · F 226 · AE 106 · NCC 23 · SEC 9  (count check ✔)
🔎 Find yourself: /find <roll no>   ·   Funnel: /status afcat-2025-2
```

**Outbox**
- Each alert has an idempotency key and is retried on failure.
- Rate limits: about 25 messages/s globally and 1 message/s per chat.
- Category-level posts go to the channel, personal DMs go only to subscribers, and the SitRep digest goes out at 9 PM.

**Personalisation**
- Subscriptions and the profile collected through `/eligible`.
- `/mydata` and `/deleteme`.
- DOB and roll numbers never leave the server.

**Reminders and ICS**
- Telegram reminders at T-7, T-3 and T-1 days before last dates. These are the primary reminder channel.
- `/calendar` returns a private token URL served through DuckDNS and Caddy. `/resetcalendar` rotates the token.
- Each event has a stable UID (`afcat-2027-1-last_date@vardi`), an incrementing SEQUENCE and a VALARM.
- Document the calendar refresh delay in the README.

**`/check` ("Is this real?")** runs these checks on forwarded text, links or PDFs:
1. **Domain verdict:**
   - exact allowlist match → official;
   - `gov.in`/`nic.in` → government domain (registration is restricted);
   - lookalike or homoglyph (e.g. `joinindianarmy-nic.in`, `.online`, `.xyz`) → likely fake;
   - URL shortener → "unknown", and the link is not resolved.
2. Fuzzy-match the text against items from the last 12 months.
3. Match the PDF's SHA-256 against stored documents.
4. Look for red flags: fees paid by UPI to personal numbers, "guaranteed selection", Gmail or WhatsApp contacts.

User URLs are never fetched (SSRF). The bot never says "100% genuine". It only says "found on an official source" or "not found on any tracked official source".

**Cache.** `/doc` sends the cached PDF by Telegram `file_id`, together with the official link and the SHA-256.

**Admin**
- Per-source status (`last_success`, errors, item counts, parser state).
- A daily summary in the admin chat and a healthchecks.io dead-man ping.
- Alerts for catalogue mismatches and list count-check failures.

## 6. Data model (SQLite in WAL mode, SQLAlchemy 2, Alembic)

**Core tables:**

| Table | Notes |
|---|---|
| `sources` | |
| `fetch_runs` | |
| `items` | unique key, type, first/last seen, baseline flag |
| `documents` | unique sha256, tg_file_id |
| `item_documents` | |
| `facts` | versioned, with evidence |
| `users` | |
| `subscriptions` | |
| `outbox` | unique idempotency_key |
| `reminders` | |
| `checks` | anonymised |
| `competitor_posts` | used for latency comparison |

**New tables:**

| Table | Columns |
|---|---|
| `entries` | synced from YAML: id, service, flying, publishes, lesser_known, rules_json, citations |
| `cycles` (replaces `exam_instances`) | entry_id, label, course_start, dob_min, dob_max, branch, `projected` flag, fact_ids |
| `courses` | academy (IMA/OTA/INA/AFA/…), label, start_date |
| `lists` | kind (written_result, ssb_callup, merit_list, final_result, marks_recommended, cutoff, final_selection, joining_list), cycle_id/course_id, document_id, stated_total, parsed_total, status (ok/partial/low_conf) |
| `list_rows` | list_id, roll_no, name, rank, entry, branch, category, gender, written, ssb, total, page. **No DOB column.** |
| `user_profiles` | dob, gender, marital, qualification_json, ncc_c, cpl, cpss_status, expected_grad |
| `user_rolls` | user_id, cycle_id, roll_no |

## 7. Tech stack (₹0)

| Area | Choice |
|---|---|
| Language and tooling | Python 3.12, `uv`, ruff, pytest, respx |
| Fetch and parse | httpx (async), selectolax/BeautifulSoup + lxml |
| PDF | pypdfium2 + pdfplumber (tables). Both are permissive licences, so the repo can be MIT. PyMuPDF would force AGPL. |
| OCR | Tesseract + pytesseract (`hin+eng`), on the VM only. These tests are skipped locally. |
| Dates and matching | dateparser plus custom EN/HI rules; rapidfuzz |
| Domain checks | tldextract, idna, confusable_homoglyphs |
| Bot | aiogram 3 |
| Scheduling | APScheduler |
| API | FastAPI + uvicorn |
| Calendar | icalendar |
| Explorer | Vanilla JS and a pinned chart library from a CDN (e.g. Chart.js), on GitHub Pages |
| Hosting | **Oracle Cloud Always Free** VM in the Mumbai/Hyderabad region, systemd, timezone Asia/Kolkata |
| HTTPS | Caddy (automatic HTTPS) + a free DuckDNS subdomain |
| Backups | Nightly SQLite `.backup` to Oracle Object Storage (free tier) |
| Monitoring | healthchecks.io free plan |
| CI | GitHub Actions |

**Fallbacks if Oracle card verification fails** (check current terms for both):
- AWS free-plan credits in the Mumbai region.
- A GitHub Actions cron job for the watcher and channel only. This has no bot and a foreign IP.

## 8. Repository structure (`Desktop\Projects\Vardi`, its own git repo)

```
Vardi/
  PLAN.md  README.md  LICENSE (MIT)  pyproject.toml  .github/workflows/ci.yml
  config/   sources.yaml entries.yaml exams.yaml lexicon.yaml allowlist.yaml list_columns.yaml
  src/vardi/
    fetch/     client.py robots.py ratelimit.py
    parse/     registry.py css_config.py generic.py custom/
    detect/    normalize.py differ.py
    classify/  rules.py
    docs/      download.py text.py ocr.py
    extract/   dates.py fields.py verify.py llm_fallback.py
    lists/     tables.py columns.py validators.py matcher.py stats.py
    catalog/   entries.py eligibility.py attempts.py projection.py
    exams/     linker.py facts.py lifecycle.py courses.py
    notify/    outbox.py format.py channel.py reminders.py digest.py
    bot/       handlers/ (start subs eligible attempts find myroll status check calendar doc mydata)
    check/     domain.py scam.py
    api/       app.py (ics, stats, json export)
    db/        models.py migrations/
    cli.py     (snapshot, fetch --dry-run, baseline, worker, bot, api, eval)
  explorer/  index.html app.js   (GitHub Pages)
  tests/     fixtures/{html,pdf,lists}/  test_*.py
  eval/      labels/{fields,lists,titles}/  backtest_projection.py  run_eval.py  reports/
  deploy/    vardi-worker.service vardi-bot.service vardi-api.service vardi-backup.{service,timer} Caddyfile
```

## 9. Build phases

Work is split into phases, not days. A phase is done when its checklist is done, not
when a date passes. Phases marked **(you)** need the project owner (accounts, browser
checks, reading official PDFs); the rest is code. Phase 4 can start any time: going
live early matters because latency and accuracy data only start once the watcher runs.

**Phase 1: core build** ✅ done
- Watcher: config, polite fetcher, parsers, differ with baseline mode, classifier, SQLite
- Alerts: outbox, Telegram sender, channel alerts with evidence, subscriber DMs
- PDFs and facts: document store, text extraction, date parser, field extraction with abstention, linker, versioned facts, corrigendum diffs, lifecycle timeline
- Lists: row extraction with validators (DOB dropped), `/find`, `/myroll` DMs
- Catalogue engine: attempts calculator, eligibility finder, cited catalogue loader
- Reminders (T-7/T-3/T-1), SitRep, ICS builder, `/check`
- Telegram bot (long polling, private chats only), CLI, systemd units, CI

**Phase 2: finish the backend** ✅ done
1. HTTP API (FastAPI, port 8010): private calendar feed per user (`/calendar`, `/resetcalendar`), JSON export of entries and cycles for the explorer
2. `/doc`: send a stored PDF by Telegram `file_id` (upload once, reuse)
3. Funnel and cut-off stats from marks lists (aggregate only)
4. Admin daily summary (per-source health, list count-check failures)
5. Alembic migrations, before the first deploy
6. Fake-site integration test on port 8011 (PLAN §14.2)
7. Added later: nightly integrity-checked backups (`vardi backup` + timer), Tesseract OCR for scanned pages (`VARDI_OCR=1`, low-confidence pages abstain), catalogue-vs-notice mismatch and "notified but not in the catalogue" lines in the admin summary, anonymous usage counters (`vardi usage`), `/privacy`, Telegram command menu, `/check` text match against recent official notices and SHA-256 check of a forwarded PDF, 24 h alert latency in the admin summary, `vardi doctor` pre-flight checks, daily re-check of recent PDFs for silent replacement (§5.1), pdfplumber table reading for lists with EN/HI header mapping (§5.3)

**Phase 3: explorer** ✅ code done (publishing waits for Pages to be enabled)
- GitHub Pages site (vanilla JS) reading `entries.json` and `cycles.json`; eligibility buckets and the attempts timeline, computed in the browser

**Phase 4: go live (you, with help)**
- BotFather bot, public channel, private admin/test channel
- Oracle VM in an India region (fallbacks in §7)
- Verify every source URL in a browser; mark `verified: true`; save one fixture per source
- Deploy worker and bot, run the baseline, channel live; start latency and competitor logging

**Phase 5: catalogue data (you + code review)**
- Fill `config/entries.yaml` (~40 entries) from the latest official notifications, every rule cited
- Confirm the Navy 10+2 B.Tech and Navy SSC `not_public` flags against the official archive
- Projection backtest on past notifications' DOB windows (code ✅ `vardi eval projection`; needs 3+ cited cycles per entry, with `exam_key` set so mismatches are reported)

**Phase 6: evaluation and launch** (tooling ✅ done; labels and launch wait on you)
- Hand-labelled sets with no pre-fill: 60–100 PDFs for fields, 10–15 lists for rows, 300 titles (formats and rules in `eval/labels/README.md`)
- ✅ `vardi eval [titles|fields|lists|projection|all]`: metrics tables (§10) with baselines; ✅ `vardi latency` (detection from HTTP Last-Modified or PDF CreationDate, pipeline p50/p95) and `vardi competitor` (manual lead/lag log); ✅ `vardi usage` (anonymous counters, 7-day return rate). ✅ optional LLM fallback verifier (`extract/llm_fallback.py`: verbatim quote must be in the PDF and the rules must read the same value from it) and its rules vs rules+LLM eval table; no provider wired in yet (needs your choice of provider, its terms and an API key)
- README results table, architecture diagram, limitations, demo GIF, launch post

**Phase 7: run and measure (about 3 weeks, 1–2 hours a day)**
- Onboard users through SSB groups, college groups and coaching contacts. Lead with value and do not spam. The explorer link is the easiest thing to share.
- Each week: label every alert (real, duplicate or cosmetic) with `vardi alerts list` / `vardi alerts label`, compare latency with competitors (`vardi competitor`, `vardi latency`), fix broken parsers.
- At the end, put the final numbers in the README and write a short write-up.
- Optionally start the non-defence catalogue.

## 10. Metrics and evaluation

| Metric | How to measure | Target / framing |
|---|---|---|
| Pipeline latency | first_seen → sent_at, p50/p95 | < 1 minute |
| Detection latency | first_seen minus estimated publish time (HTTP Last-Modified, PDF CreationDate) | Below the polling interval |
| Competitive latency | Our alert vs. the first post on 3–5 large Telegram channels (`t.me/s/<channel>` preview or manual log) | Median lead/lag and win rate; report honestly even if slower |
| Change-detection precision | Manually label every alert for 2–4 weeks | ≥ 95% |
| Recall (sample) | Cross-check against Employment News and aggregator lists | Report the number |
| Classification | Macro-F1 on 300 labelled titles | Report the number |
| Field extraction | Per-field accuracy, **precision@shown** and **coverage** on held-out PDFs | "Wrong date shown" ≈ 0 (selective prediction) |
| Baselines | Naive regex vs. Vardi rules vs. rules plus LLM fallback | Show the improvement |
| List extraction | Row precision/recall, exact roll-number match, count-check pass rate on 10–15 lists | ≥ 99% of rows correct when the count check passes |
| Projection backtest | Predict cycle N's DOB window from N-1/N-2 and compare with the actual window | Exact-match % and mean error in days |
| Catalogue | Entries covered, % of rules with citations, mismatch alerts raised | 40+ entries, 100% cited |
| Uptime | Per-source fetch success rate, worker uptime | ≥ 99% |
| Users | Users, channel subscribers, 7-day retention, use of `/eligible`, `/attempts` and `/find`, explorer visits, scams flagged | Real numbers |
| Cost | Monthly spend | **₹0** |

## 11. Ethics, legal and privacy
- **Disclaimers:** "Unofficial; verify with the official PDF" appears everywhere. Eligibility and attempts are labelled "indicative", and projected cycles are labelled "estimate".
- **Respect for sources:** no government emblems or logos, and no imitation of any government site. Crawling is polite. No CAPTCHA or login bypass.
- **Lists:**
  - They are official public documents, indexed only for lookup.
  - No bulk export, no public or search-indexable pages of names, and lookups are rate-limited.
  - The DOB column is dropped at ingest.
  - Data is removed when someone requests it.
- **Users:**
  - DOB, roll numbers and profile are kept to a minimum and can be deleted with `/deleteme`.
  - They are never sent to any third-party API.
  - The explorer runs entirely client-side.
  - Designed with India's DPDP Act 2023 in mind.

## 12. Working rules on this machine (another session runs in parallel)
- Work only inside `C:\Users\Mayank Sharma\Desktop\Projects\Vardi`, in its **own** git repo (initialised only when the user asks).
- **Never touch the `ezbi` folder** or the home-directory git repo.
- Commit or push only when the user asks.
- **No WSL and no Docker.** Never stop or restart `ezbi-*` containers. Use a plain Python venv via `uv`.
- **Ports:** local API on **8010**, fake-site test server on **8011**. **Never use 8000** (the other session's gateway).
- Do not install Playwright or Chromium locally.
- **Keep the load light:**
  - Run small pytest runs only.
  - Run bulk OCR, evaluation and list parsing on the VM.
  - Do not run long-lived schedulers locally.
  - Hit real sites from the laptop as little as possible. Save fixtures once and work from them.

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| A site blocks or geo-blocks the VM | India-region VM and polite rates. If a site is still blocked, document it and drop the source |
| Parsers break when layouts change | Golden tests, degraded detection, generic fallback, admin alert |
| A wrong date is shown | Abstention, evidence, sanity checks, disclaimer |
| A list row is wrong (name or rank) | Validators and the count check; warnings on partial lists; never state a definite "fail" |
| Eligibility or attempts are wrong | Cited rules, notification facts override projections, "estimate/indicative" labels, mismatch alerts, backtest |
| An entry's rules change from year to year | Catalogue versioned in git, cycle-specific DOB windows, mismatch detection |
| Oracle card verification fails | AWS credits or the GitHub Actions fallback |
| Few users | Explorer link, channel discoverability, communities. Even 30–50 retained real users is a strong signal |
| Telegram rate limits | Outbox rate limiter, channel for broadcast |
| Hindi or scanned PDFs | OCR confidence plus abstention; optional LLM fallback with verifier |

## 14. Verification (end-to-end testing)
1. **`uv run pytest`** covers:
   - Unit tests for dates, the differ, the classifier and domain checks.
   - Golden parser tests.
   - **Lists:** fixture PDFs produce rows matching an expected CSV; the count-check failure case is tested; the DOB column is dropped.
   - **Eligibility:** table-driven profiles. For example, a 21-year-old unmarried male B.Tech final-year student should see TGC, SSC Tech, AFCAT, CDS and Navy SSC. A 17-year-old with 12th PCM and JEE Main should see NDA, TES and Navy 10+2 B.Tech.
   - **Attempts:** expected cycles for fixed DOBs, separate flying and ground counts, and CPSS "failed" → 0 flying attempts.
   - **Projection backtest** on past notifications' DOB windows.
2. **Fake-site integration test** (serve fixtures with `python -m http.server 8011`):
   - The baseline run sends 0 alerts.
   - Adding an item produces exactly 1 alert, delivered to the private test channel.
   - A corrigendum fixture produces a diff alert and a new fact version.
   - A merit-list fixture creates the list, DMs the `/myroll` user, and `/find` returns the correct row.
3. **Real sources:** run `vardi fetch --source <id> --dry-run` once per source and inspect the parsed items.
4. **VM:** `systemctl status vardi-*`, healthchecks.io green, daily admin summary arrives.
5. **Bot:** exercise `/eligible`, `/attempts`, `/find`, `/status`, `/check` (sample fake domains and one official PDF), `/doc`, and `/deleteme` (the user's rows must be gone).
6. **Explorer:** fill a profile on GitHub Pages. Results must match the bot's (same JSON), and the Network tab must show no personal data sent.
7. **ICS:** subscribe a test user in Google Calendar, change a fact, and confirm the SEQUENCE updates (refresh may lag). Confirm reminders fire at T-7, T-3 and T-1.
8. **Evaluation:** `vardi eval all` prints the fields, lists, titles and projection tables for the README.

## 15. Interview talking points
- **Heterogeneous, changing sites:** config-driven parsers, degraded detection, golden tests.
- **Change detection without noise:** normalised item diffing, baseline mode.
- **Never show wrong data:** evidence-grounded extraction, abstention, list validators and count checks, cited eligibility rules.
- **Rules that change over time:** versioned facts, cycle projection with backtesting, mismatch alerts.
- **Reliable delivery:** outbox and idempotency, Telegram `file_id` scaling on result day.
- **Security and privacy:** SSRF-safe `/check`, homoglyph detection, strict TLS, DOB dropped at ingest, client-side explorer.
- **Cost:** a ₹0 production system with real users and measured numbers.

## 16. References checked during planning
- UPSC "Marks of Recommended Candidates" (NDA) PDF: https://www.upsc.gov.in/uploads/2026/05/NDA-Marks-of-Recommended-Candidates-E.pdf
- CDS 2 2025 marks release (SSBCrack): https://www.ssbcrack.com/2026/08/cds-2-2025-marks-of-recommended-candidates-released.html
- AFCAT "selected candidates to join AFA" list, Jul 2023 (official PDF): https://afcat.cdac.in/AFCAT/assets/images/news/Jul2023/13-Jun-23_SELECTION_LIST_FINAL_JUL_2023.pdf
- AFCAT 2 2025 merit list, 744 candidates (Free Press Journal): https://www.freepressjournal.in/education/afcat-2-merit-list-2025-released-at-afcatcdacin-744-candidates-recommended-by-indian-air-force
- TGC 144 merit list (SSBCrack): https://shop.ssbcrack.com/blogs/blog/indian-army-releases-tgc-144-merit-list-for-january-2027-course-48-candidates-recommended
- Navy 10+2 B.Tech via JEE Main (Careers360): https://news.careers360.com/indian-navy-recruitment-2026-applications-open-for-10-plus-2-btech-cadet-entry-selection-via-jee-main-60-vacancies-me-ece-jnu
- CPSS overview (SSBCrackExams): https://ssbcrackexams.com/cpss-test-afcat/
- AFCAT eligibility (PW): https://www.pw.live/defence/exams/afcat-eligibility-criteria
- AFCAT age limit (Adda247): https://www.adda247.com/defence-jobs/afcat-eligibility-criteria

*Open items to confirm during the build:*
- Whether Navy 10+2 B.Tech and SSC Tech publish any public list (Day 13).
- Official confirmation of the CPSS one-time rule.
- The current domain of the Army recruitment site (.nic.in vs .gov.in).
- Each entry's exact age reference date for each cycle.
