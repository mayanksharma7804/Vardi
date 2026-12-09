# Vardi

**Official-source defence recruitment alerts, results tracker, eligibility finder and attempts calculator.**

> ⚠️ Vardi is an **unofficial** project. It is not affiliated with any government body, armed force or recruiting agency. Always verify information with the official PDF on the official website.

Vardi watches only official recruitment websites (UPSC, AFCAT, Join Indian Army, Join Indian Navy, Coast Guard, SSC and others), detects new notices, extracts key details with evidence from the official PDF, and sends alerts on Telegram.

See [PLAN.md](PLAN.md) for the full design and roadmap.

## Status

Work in progress — Week 1 (watcher). Implemented so far:

- Source registry (`config/sources.yaml`) with validation
- Polite fetcher (robots.txt, per-host rate limit, conditional GET, retries, strict TLS)
- Parsers: CSS-config parser and generic-links fallback
- Normalizer, item keys and differ with baseline mode
- Rule-based classifier (English + Hindi lexicon, 11 document types)
- SQLite storage
- CLI: `vardi sources`, `vardi snapshot`, `vardi fetch --dry-run`

## Development

```bash
uv sync
uv run pytest
uv run vardi sources
uv run vardi fetch --source upsc --dry-run
```

## License

MIT
