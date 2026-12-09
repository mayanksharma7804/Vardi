# Vardi

**Official-source defence recruitment alerts, results tracker, eligibility finder and attempts calculator.**

> ⚠️ Vardi is an **unofficial** project. It is not affiliated with any government body, armed force or recruiting agency. Always verify information with the official PDF on the official website.

Vardi watches only official recruitment websites (UPSC, AFCAT, Join Indian Army, Join Indian Navy, Coast Guard, SSC and others), detects new notices, extracts key details with evidence from the official PDF, and sends alerts on Telegram.

See [PLAN.md](PLAN.md) for the full design and roadmap.

## Status

Work in progress. Built and tested so far (no real eligibility rules yet; those must be cited from official notifications first):

**Watcher**
- Source registry (`config/sources.yaml`) with validation. Every source is still `verified: false`
- Polite fetcher: robots.txt, per-host rate limit, conditional GET, retries, size cap, strict TLS
- Parsers: CSS-config parser and generic-links fallback, with degraded-source detection and HTML snapshots
- Normalizer, item keys and differ with baseline mode
- Rule-based classifier (English + Hindi lexicon, 11 document types)
- SQLite storage (WAL)

**Alerts**
- Outbox with idempotency keys, Telegram sender with rate limits and `retry_after` handling
- Alert formatting with per-field evidence (`[p.N]`), corrigendum diffs and the PDF's SHA-256
- Worker loop with healthcheck ping; systemd unit in `deploy/`

**PDFs and facts**
- Content-addressed PDF store, per-page text extraction, scanned-page detection (OCR hook)
- Indian date parser (day-first, Hindi months, Devanagari digits)
- Field extraction with evidence, confidence, sanity checks and abstention
- Exam linker (`config/exams.yaml`), versioned facts and corrigendum change detection

**Catalogue and lists**
- Attempts calculator from per-cycle DOB windows, projected cycles marked "estimate", flying counted separately, CPSS status
- Eligibility finder: apply now / upcoming / future buckets, reasons for ineligibility, lesser-known entries
- List row extraction with validators (serial continuity, duplicates, stated total), DOB column dropped; roll-number lookup

**CLI:** `vardi sources`, `vardi snapshot`, `vardi fetch --dry-run`, `vardi run --once`, `vardi status`, `vardi worker`

**Not built yet:** Telegram bot commands, entry catalogue (`entries.yaml`), reminders/ICS, `/check`, explorer site, evaluation sets.

## Development

```bash
uv sync
uv run pytest
uv run vardi sources
uv run vardi fetch --source upsc --dry-run
```

## License

MIT
