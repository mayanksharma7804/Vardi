# Vardi

**Official-source defence recruitment alerts, results tracker, eligibility finder and attempts calculator.**

> ⚠️ Vardi is an **unofficial** project. It is not affiliated with any government body, armed force or recruiting agency. Always verify information with the official PDF on the official website.

Vardi watches only official recruitment websites (UPSC, AFCAT, Join Indian Army, Join Indian Navy, Coast Guard, SSC and others), detects new notices, extracts key details with evidence from the official PDF, and sends alerts on Telegram.

See [PLAN.md](PLAN.md) for the full design and roadmap.

## How it works

```mermaid
flowchart TD
    S[Official sites<br/>UPSC, AFCAT, Army, Navy, ...] -->|polite fetch:<br/>robots.txt, 1 req/host, conditional GET| P[Parse + diff<br/>baseline mode]
    P --> C[Classify title<br/>EN + HI rules]
    C --> D[PDF: SHA-256, text, OCR if scanned]
    D --> F[Fields with evidence<br/>abstain when unsure]
    D --> L[List rows: ruled tables<br/>EN/HI headers, text lines,<br/>or a bare roll-number grid<br/>count check, DOB dropped]
    F --> V[Versioned facts<br/>corrigendum diffs]
    V --> O[(Outbox<br/>idempotent)]
    L --> O
    O --> CH[Telegram channel]
    O --> DM[Bot DMs, reminders]
    V --> ICS[ICS calendar feed]
    CAT[config/entries.yaml<br/>cited rules] --> E[Eligibility + attempts]
    E --> BOT[Bot /eligible /attempts]
    E --> X[Explorer on GitHub Pages<br/>runs in the browser]
```

Three processes share one SQLite file (WAL): `vardi worker` (watch, extract, send),
`vardi bot` (long polling, private chats only) and `vardi api` (calendar feeds). Nothing
listens on a public port except the optional calendar feed behind Caddy.

## Limitations

- **Unofficial.** Vardi can be wrong or late. Every alert links the official PDF; that PDF is the truth.
- **Abstains instead of guessing.** A date is shown only with high confidence and a page reference, so some alerts carry fewer details than the PDF has.
- **No LLM by default.** An optional fallback can ask a model for fields the rules missed, but an answer is kept only if its quote is word for word in the PDF and Vardi's own parser reads the same value from it. No provider is configured; only public PDF text would ever be sent.
- **Eligibility and attempts are indicative.** They come from hand-cited rules; future cycles are projections marked "estimate". Physical and medical standards are not checked.
- **Lists can be partly read.** When the parsed row count does not match the stated total, the list is marked partial and `/find` says so. "Not found" never means "not selected".
- **Some entries publish nothing publicly** (for example joining letters sent by email); Vardi says so instead of tracking them.
- **Scanned PDFs** need Tesseract on the server; low-confidence OCR pages are not used for dates.
- **Sites change.** A layout change can break a parser until it is fixed; the admin is alerted when a source looks degraded.
- **CPSS one-attempt rule** is taken from coaching sources and still needs an official citation.
- **Calendar apps refresh subscribed feeds slowly** (often hours); Telegram reminders are the reliable channel.

## Status

Work in progress. Built and tested (387 tests), not yet deployed. No real eligibility rules are included: `config/entries.yaml` must be filled from official notifications, each rule with a citation (see `config/entries.example.yaml`).

**Watcher**
- Source registry (`config/sources.yaml`) with validation. Every source is still `verified: false`
- Polite fetcher: robots.txt, per-host rate limit, conditional GET, retries, size cap, strict TLS
- Parsers: CSS-config parser and generic-links fallback, with degraded-source detection and HTML snapshots
- Normalizer, item keys and differ with baseline mode
- Rule-based classifier (English + Hindi lexicon, 11 document types)
- SQLite storage (WAL)

**Alerts**
- Outbox with idempotency keys, scheduled sends, Telegram rate limits and `retry_after` handling
- Channel alerts with per-field evidence (`[p.N]`), corrigendum diffs and the PDF's SHA-256
- Personal DMs to subscribers of an exam family
- Deadline reminders (T-7, T-3, T-1 at 09:00 IST) that follow corrigenda
- 9 PM SitRep digest; ICS calendar feed (stable UIDs, SEQUENCE bumps on corrigenda)

**PDFs and facts**
- Content-addressed PDF store, per-page text extraction, scanned-page detection, Tesseract OCR (hin+eng, VM only, `VARDI_OCR=1`); fields from low-confidence OCR pages are not shown
- Indian date parser (day-first, Hindi months, Devanagari digits)
- Field extraction with evidence, confidence, sanity checks and abstention
- Exam linker (`config/exams.yaml`), versioned facts, corrigendum change detection
- Daily re-check (06:30 IST, conditional GET, at most 40 newest) of recent notice PDFs: a file replaced at the same link becomes a "PDF updated" alert (channel and the exam's followers) with the changed dates
- Lifecycle timeline per exam cycle: done / expected (median of past cycles) / not public

**Results and lists**
- List rows with validators (serial continuity, duplicates, stated total), DOB column dropped at ingest
- Course label read from the list ("course starting Jun 2026") and shown in `/find` and roll-number DMs
- Lists stored for `/find`; `/myroll` watchers get a DM (found, honest "not found in our reading", or "could not read")

**Catalogue**
- Cited entry catalogue loader: refuses rules without a citation on a tracked official host
- Attempts calculator (per-cycle DOB windows, projected cycles marked "estimate", flying counted separately, CPSS status)
- Eligibility finder: apply now / within a year / later, reasons for ineligibility, lesser-known entries

**Bot** (Telegram long polling, private chats only)
- `/subscribe` `/unsubscribe` `/subs` `/upcoming` `/exams` `/status` `/cutoff` `/myroll` `/find` `/check` `/doc` `/calendar` `/resetcalendar` `/profile` `/eligible` `/attempts` `/mydata` `/deleteme` `/privacy`
- `/check` never opens links: exact-host allowlist, gov.in/nic.in, look-alike and homoglyph domains, shorteners, scam red flags, and whether the message matches a notice seen on an official site in the last 12 months; a forwarded PDF is compared by SHA-256 with the PDFs saved from official sites (fetched from Telegram, not kept)
- `/doc` sends stored PDFs by cached Telegram `file_id` (uploaded once)
- Command menu registered with Telegram at start (`setMyCommands`); deep link `t.me/<bot>?start=<exam>` follows an exam in one tap (channel posts carry it when `VARDI_BOT_USERNAME` is set)

**HTTP API** (FastAPI on 127.0.0.1:8010 behind Caddy): public and per-user private calendar feeds

**Explorer** (`explorer/`, static, for GitHub Pages): eligibility and attempts computed in the browser from exported JSON; a parity test keeps its JavaScript identical to the Python engine

**Operations:** Alembic migrations (`vardi migrate`), nightly integrity-checked backups (`vardi backup` + systemd timer), daily admin summary (including catalogue-vs-notice mismatches and notified cycles missing from the catalogue), funnel and cut-off stats, systemd units, Caddyfile, fake-site integration test over real HTTP

**Evaluation** (`vardi eval`; labelling guide in `eval/labels/README.md`)
- Titles: macro-F1 of the rules vs a naive keyword baseline
- Fields: precision@shown, coverage and wrong values shown, vs a naive "keyword + first date" baseline, on a dev/test split
- Lists: row precision/recall on roll numbers, exact name match, count-check pass rate
- Projection backtest: each cited cycle predicted from the ones before it (exact match, mean error in days)
- Recall sample: defence notices listed in Employment News that Vardi also caught on official sites, and how many days earlier (`vardi recall`)
- Change-detection precision: label each sent alert real / duplicate / cosmetic by hand (`vardi alerts list|label|report`)
- Usage without tracking people: anonymous daily command counters, risky `/check` count, users back 7+ days after joining (`vardi usage`)
- Latency: PDF upload (HTTP Last-Modified, else the PDF CreationDate as an upper bound) → first seen, first seen → posted (p50/p95), and lead/lag against other channels logged by hand (`vardi competitor`)

**CLI:** `vardi sources | snapshot | fetch --dry-run | run --once | status | timeline | check | ics | export | migrate | doctor | backup | eval | alerts | recall | usage | latency | competitor | worker | bot | api`

**Not built yet:** the labelled sets themselves (they must be typed by hand from official PDFs), the optional LLM fallback.

## Development

```bash
uv sync
uv run pytest
uv run vardi sources
uv run vardi fetch --source upsc --dry-run
uv run vardi check "https://joinindianarmy-nic.in/apply"
uv run vardi doctor          # what is still missing before deploy
uv run vardi telegram-test   # token works? sends a test message to the admin chat
uv run vardi eval all        # accuracy report from eval/labels (see eval/labels/README.md)
```

## License

MIT
