# Vardi

**Official-source defence recruitment alerts, results tracker, eligibility finder and attempts calculator.**

> ⚠️ Vardi is an **unofficial** project. It is not affiliated with any government body, armed force or recruiting agency. Always verify information with the official PDF on the official website.

Vardi watches only official recruitment websites (UPSC, AFCAT, Join Indian Army, Join Indian Navy, Coast Guard, SSC and others), detects new notices, extracts key details with evidence from the official PDF, and sends alerts on Telegram.

See [PLAN.md](PLAN.md) for the full design and roadmap.

## Status

Work in progress. Built and tested (237 tests), not yet deployed. No real eligibility rules are included: `config/entries.yaml` must be filled from official notifications, each rule with a citation (see `config/entries.example.yaml`).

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
- Content-addressed PDF store, per-page text extraction, scanned-page detection (OCR hook)
- Indian date parser (day-first, Hindi months, Devanagari digits)
- Field extraction with evidence, confidence, sanity checks and abstention
- Exam linker (`config/exams.yaml`), versioned facts, corrigendum change detection
- Lifecycle timeline per exam cycle: done / expected (median of past cycles) / not public

**Results and lists**
- List rows with validators (serial continuity, duplicates, stated total), DOB column dropped at ingest
- Lists stored for `/find`; `/myroll` watchers get a DM (found, honest "not found in our reading", or "could not read")

**Catalogue**
- Cited entry catalogue loader: refuses rules without a citation on a tracked official host
- Attempts calculator (per-cycle DOB windows, projected cycles marked "estimate", flying counted separately, CPSS status)
- Eligibility finder: apply now / within a year / later, reasons for ineligibility, lesser-known entries

**Bot** (Telegram long polling, private chats only)
- `/subscribe` `/unsubscribe` `/subs` `/exams` `/status` `/myroll` `/find` `/check` `/profile` `/eligible` `/attempts` `/mydata` `/deleteme`
- `/check` never opens links: exact-host allowlist, gov.in/nic.in, look-alike and homoglyph domains, shorteners, scam red flags

**CLI:** `vardi sources | snapshot | fetch --dry-run | run --once | status | timeline | check | ics | worker | bot`

**Not built yet:** HTTP API for the calendar feed, `/doc` file cache, funnel and cut-off stats, the GitHub Pages explorer, Alembic migrations, evaluation sets.

## Development

```bash
uv sync
uv run pytest
uv run vardi sources
uv run vardi fetch --source upsc --dry-run
uv run vardi check "https://joinindianarmy-nic.in/apply"
```

## License

MIT
