"""Command-line interface.

    vardi sources                         list configured sources
    vardi snapshot <id> [--out DIR]       save a source page as an HTML fixture
    vardi fetch --source <id> --dry-run   fetch + parse + classify, print, store nothing
    vardi run --once [--source <id>]      one watcher cycle (stores items; baseline first)
    vardi status                          per-source health from the database
    vardi worker                          run forever: watch sources, send alerts (VM only)
    vardi eval [titles|fields|lists|projection|all]   accuracy report from eval/labels
    vardi doctor                          read-only check of config, settings, database, OCR
    vardi telegram-test [--channel]       check the token, send a test message to admin (+channel)
    vardi backup [--keep 14]              integrity-checked database copy (nightly timer)
    vardi usage [--days 7]                users, retention, command counts (anonymous)
    vardi alerts list|label|report        hand-label sent alerts; change-detection precision
    vardi recall [--days 90]              recall vs Employment News (a sample of what to catch)
    vardi latency                         alert latency, lead/lag vs other channels
    vardi competitor <@ch> <item> "<time>"  log another channel's post time (IST)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from pathlib import Path

from vardi.classify.rules import classify
from vardi.config import get_source, load_sources
from vardi.fetch.client import FetchError, PoliteFetcher
from vardi.parse.parsers import parse_page

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "html"


def _print(s: str = "") -> None:
    sys.stdout.buffer.write((s + "\n").encode("utf-8", errors="replace"))


def cmd_sources(_args) -> int:
    for s in load_sources():
        flag = "verified" if s.verified else "UNVERIFIED"
        state = "" if s.enabled else " (disabled)"
        _print(f"{s.id:18} {s.category:10} {s.parser:7} every {s.interval_min:>3}m  {flag:10} {s.url}{state}")
    return 0


async def _fetch_html(source_id: str) -> tuple[str, str]:
    src = get_source(source_id)
    async with PoliteFetcher() as f:
        res = await f.fetch(src.url)
    if res.status >= 400:
        raise FetchError(f"HTTP {res.status}")
    return res.text(), res.url


def cmd_snapshot(args) -> int:
    html, _ = asyncio.run(_fetch_html(args.source))
    out = Path(args.out) if args.out else FIXTURE_DIR / args.source
    out.mkdir(parents=True, exist_ok=True)
    from datetime import date

    path = out / f"{date.today().isoformat()}.html"
    path.write_text(html, encoding="utf-8")
    _print(f"saved {path} ({len(html)} chars)")
    return 0


def cmd_fetch(args) -> int:
    if not args.dry_run:
        _print("only --dry-run is supported here; use `vardi run --once` to store items")
        return 2
    src = get_source(args.source)
    html, final_url = asyncio.run(_fetch_html(args.source))
    res = parse_page(html, final_url, src)
    _print(f"{src.id}: {len(res.items)} items via {res.parser_used}"
           + (" (FELL BACK)" if res.fell_back else ""))
    for w in res.warnings:
        _print(f"  warning: {w}")
    for it in res.items[: args.limit]:
        c = classify(it.title)
        _print(f"  [{c.type.value:17} {c.confidence:.1f}] {it.title[:90]}")
        if it.url:
            _print(f"      {it.url}")
    return 0


def cmd_run(args) -> int:
    from vardi.db.models import init_db, make_engine
    from vardi.pipeline import run_source_once

    if not args.once:
        _print("continuous mode arrives with the scheduler; use --once")
        return 2
    sources = [get_source(args.source)] if args.source else [s for s in load_sources() if s.enabled]
    session = init_db(make_engine(args.db))()

    async def go():
        async with PoliteFetcher() as f:
            results = await asyncio.gather(*(run_source_once(f, session, s) for s in sources))
        return results

    for r in asyncio.run(go()):
        extra = f" baseline={r.diff.baseline}" if r.diff else ""
        _print(f"{r.source_id:18} {r.status:12} new={len(r.new_items)}{extra}"
               + (f"  error={r.error}" if r.error else ""))
        for it in r.new_items:
            _print(f"    + [{it.type}] {it.title_norm[:90]}")
    return 0


def cmd_status(args) -> int:
    from sqlalchemy import select

    from vardi.db.models import SourceState, init_db, make_engine

    session = init_db(make_engine(args.db))()
    for st in session.scalars(select(SourceState).order_by(SourceState.id)):
        last = st.last_success_at.strftime("%Y-%m-%d %H:%M") if st.last_success_at else "never"
        _print(f"{st.id:18} {st.status:9} last_ok={last:16} items={st.last_item_count or 0:<4} "
               f"{st.last_error or ''}")
    return 0


def cmd_timeline(args) -> int:
    from vardi.db.models import init_db, make_engine
    from vardi.exams.lifecycle import timeline

    session = init_db(make_engine(args.db))()
    _print(timeline(session, args.exam_key).render())
    return 0


def cmd_ics(args) -> int:
    from vardi.db.models import init_db, make_engine
    from vardi.notify.ics import build_calendar

    session = init_db(make_engine(args.db))()
    ics = build_calendar(session, args.exam_keys)
    if args.output:
        Path(args.output).write_bytes(ics.encode("utf-8"))
        _print(f"wrote {args.output}")
    else:
        _print(ics)
    return 0


def cmd_check(args) -> int:
    from vardi.check.domain import official_hosts
    from vardi.check.scam import check_text

    _print(check_text(args.text, official_hosts(load_sources())).summary())
    return 0


def cmd_worker(args) -> int:
    import logging

    from vardi.db.models import init_db, make_engine
    from vardi.settings import load_settings
    from vardi.worker import run_forever

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    if not settings.telegram_enabled:
        _print("warning: Telegram not configured (VARDI_BOT_TOKEN / VARDI_CHANNEL_ID); alerts only stored")
    session = init_db(make_engine(args.db or settings.db_path))()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run_forever(session, settings))
    return 0


def cmd_bot(args) -> int:
    import logging

    from vardi.bot.commands import BotContext
    from vardi.bot.poller import poll_forever, register_menu
    from vardi.catalog.entries import load_catalogue
    from vardi.check.domain import official_hosts
    from vardi.db.models import init_db, make_engine
    from vardi.notify.telegram import TelegramClient
    from vardi.settings import load_settings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    if not settings.bot_token:
        _print("error: set VARDI_BOT_TOKEN")
        return 1
    make_session = init_db(make_engine(args.db or settings.db_path))
    hosts = official_hosts(load_sources())
    rules, cycles = load_catalogue(hosts=hosts)
    _print(f"catalogue: {len(rules)} entries, {len(cycles)} cycles (incl. projected)")
    ctx = BotContext(official_hosts=hosts, rules=rules, cycles=cycles, public_url=settings.public_url)

    async def go():
        client = TelegramClient(settings.bot_token)
        try:
            await register_menu(client)
            await poll_forever(make_session, client, ctx)
        finally:
            await client.aclose()

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(go())
    return 0


def cmd_api(args) -> int:
    import uvicorn

    from vardi.api.app import create_app
    from vardi.db.models import init_db, make_engine
    from vardi.settings import load_settings

    settings = load_settings()
    app = create_app(init_db(make_engine(args.db or settings.db_path)))
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True, server_header=False)
    return 0


def cmd_migrate(args) -> int:
    from vardi.db.migrate import migrate
    from vardi.db.models import make_engine
    from vardi.settings import load_settings

    rev = migrate(make_engine(args.db or load_settings().db_path))
    _print(f"database schema at revision {rev}")
    return 0


def cmd_export(args) -> int:
    from datetime import date

    from vardi.catalog.entries import read_catalogue
    from vardi.catalog.export import write_export

    paths = write_export(read_catalogue(Path(args.catalogue) if args.catalogue else None),
                         Path(args.out), date.today())
    _print("wrote " + ", ".join(str(p) for p in paths))
    return 0


def cmd_doctor(args) -> int:
    from vardi.db.models import DEFAULT_DB_PATH
    from vardi.doctor import FAIL, run_checks
    from vardi.settings import load_settings

    settings = load_settings()
    db = Path(args.db or settings.db_path or DEFAULT_DB_PATH)
    checks = run_checks(settings, db)
    for ch in checks:
        _print(ch.render())
    failed = sum(ch.level == FAIL for ch in checks)
    _print(f"\n{failed} problem(s) to fix before starting the services." if failed else "\nReady.")
    return 1 if failed else 0


def cmd_telegram_test(args) -> int:
    from vardi.notify.telegram import TelegramClient, TelegramError
    from vardi.settings import load_settings

    settings = load_settings()
    if not settings.bot_token:
        _print("error: set VARDI_BOT_TOKEN")
        return 1
    targets = [("admin chat", settings.admin_chat_id)]
    if args.channel:
        targets.append(("channel", settings.channel_id))

    async def go() -> int:
        client = TelegramClient(settings.bot_token)
        failed = 0
        try:
            try:
                me = await client.get_me()
            except TelegramError as e:  # message never contains the token
                _print(f"token check failed: {e}")
                return 1
            _print(f"bot: @{me.get('username')} (id {me.get('id')})")
            if settings.bot_username and settings.bot_username.lower() != str(me.get("username", "")).lower():
                _print(f"warning: VARDI_BOT_USERNAME is {settings.bot_username}, Telegram says {me.get('username')}")
            for name, chat in targets:
                if not chat:
                    _print(f"{name}: not configured, skipped")
                    continue
                try:
                    await client.send_message(chat, "✅ Vardi test message. Setup works; you can delete this.")
                    _print(f"{name} ({chat}): sent")
                except TelegramError as e:
                    failed += 1
                    _print(f"{name} ({chat}): FAILED: {e} (is the bot an admin of the channel / has it been started?)")
        finally:
            await client.aclose()
        return 1 if failed else 0

    return asyncio.run(go())


def cmd_backup(args) -> int:
    from vardi.backup import backup_db
    from vardi.db.models import DEFAULT_DB_PATH

    db = Path(args.db) if args.db else DEFAULT_DB_PATH
    out = Path(args.dir) if args.dir else db.parent / "backups"
    try:
        dest = backup_db(db, out, keep=args.keep)
    except (FileNotFoundError, ValueError) as e:
        _print(str(e))
        return 2
    _print(f"backup ok: {dest} ({dest.stat().st_size // 1024} KiB)")
    return 0


def cmd_usage(args) -> int:
    from datetime import date

    from vardi.db.models import init_db, make_engine
    from vardi.users.usage import render_usage

    session = init_db(make_engine(args.db))()
    _print(render_usage(session, date.today(), days=args.days))
    return 0


def cmd_alerts(args) -> int:
    from vardi.db.models import init_db, make_engine
    from vardi.eval.alerts import (
        render_precision,
        render_unlabelled,
        sent_alerts,
        set_label,
        since_days,
    )

    session = init_db(make_engine(args.db))()
    if args.action == "label":
        if args.item_id is None or args.label is None:
            _print("usage: vardi alerts label <item id> real|duplicate|cosmetic [--note ...]")
            return 2
        try:
            set_label(session, args.item_id, args.label, args.note)
        except ValueError as e:
            _print(str(e))
            return 2
        session.commit()
        _print(f"item {args.item_id}: {args.label}")
        return 0
    alerts = sent_alerts(session, since=since_days(args.days))
    _print(render_unlabelled(alerts) if args.action == "list" else render_precision(alerts, args.days))
    return 0


def cmd_recall(args) -> int:
    from vardi.db.models import init_db, make_engine
    from vardi.eval.recall import recall_rows, render_recall, since_days

    session = init_db(make_engine(args.db))()
    _print(render_recall(recall_rows(session, since=since_days(args.days)), args.days))
    return 0


def cmd_latency(args) -> int:
    from vardi.db.models import init_db, make_engine
    from vardi.eval.latency import render_latency

    session = init_db(make_engine(args.db))()
    _print(render_latency(session))
    return 0


def cmd_competitor(args) -> int:
    from datetime import datetime

    from vardi.db.models import init_db, make_engine
    from vardi.eval.latency import log_competitor
    from vardi.notify.reminders import IST

    try:
        posted = datetime.strptime(args.posted_at, "%Y-%m-%d %H:%M").replace(tzinfo=IST)
    except ValueError:
        _print('time must look like "2027-01-05 10:32" (IST, as Telegram shows it)')
        return 2
    session = init_db(make_engine(args.db))()
    try:
        log_competitor(session, args.channel, args.item_id, posted, args.note)
    except ValueError as e:
        _print(str(e))
        return 2
    session.commit()
    _print(f"logged {args.channel} for item {args.item_id} at {posted:%d %b %Y %H:%M} IST")
    return 0


def cmd_eval(args) -> int:
    from vardi.eval.run import run_eval

    report = run_eval(args.which, labels=Path(args.labels) if args.labels else None,
                      split=None if args.split == "all" else args.split,
                      catalogue=Path(args.catalogue) if args.catalogue else None)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8", newline="\n")
        _print(f"wrote {out}")
    else:
        _print(report)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="vardi", description="Vardi watcher (unofficial)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sources").set_defaults(func=cmd_sources)
    sp = sub.add_parser("snapshot")
    sp.add_argument("source")
    sp.add_argument("--out")
    sp.set_defaults(func=cmd_snapshot)
    fp = sub.add_parser("fetch")
    fp.add_argument("--source", required=True)
    fp.add_argument("--dry-run", action="store_true")
    fp.add_argument("--limit", type=int, default=40)
    fp.set_defaults(func=cmd_fetch)
    rp = sub.add_parser("run")
    rp.add_argument("--once", action="store_true")
    rp.add_argument("--source")
    rp.add_argument("--db")
    rp.set_defaults(func=cmd_run)
    stp = sub.add_parser("status")
    stp.add_argument("--db")
    stp.set_defaults(func=cmd_status)
    tp = sub.add_parser("timeline", help="lifecycle of one exam cycle, e.g. afcat-2027-1")
    tp.add_argument("exam_key")
    tp.add_argument("--db")
    tp.set_defaults(func=cmd_timeline)
    ip = sub.add_parser("ics", help="calendar of deadlines for exam cycles, e.g. afcat-2027-1")
    ip.add_argument("exam_keys", nargs="+")
    ip.add_argument("--db")
    ip.add_argument("-o", "--output")
    ip.set_defaults(func=cmd_ics)
    cp = sub.add_parser("check", help="is this link/message from an official source? (never opens links)")
    cp.add_argument("text")
    cp.set_defaults(func=cmd_check)
    bp = sub.add_parser("bot", help="run the Telegram bot (long polling)")
    bp.add_argument("--db")
    bp.set_defaults(func=cmd_bot)
    ap = sub.add_parser("api", help="HTTP API: calendar feeds (default 127.0.0.1:8010)")
    ap.add_argument("--db")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8010)
    ap.set_defaults(func=cmd_api)
    mp = sub.add_parser("migrate", help="upgrade the database schema (run after every update)")
    mp.add_argument("--db")
    mp.set_defaults(func=cmd_migrate)
    ep = sub.add_parser("export", help="write entries.json and cycles.json for the explorer")
    ep.add_argument("--out", default="explorer/data")
    ep.add_argument("--catalogue", help="default: config/entries.yaml")
    ep.set_defaults(func=cmd_export)
    evp = sub.add_parser("eval", help="accuracy report from the hand-labelled sets in eval/labels")
    evp.add_argument("which", nargs="?", default="all", choices=["all", "titles", "fields", "lists", "projection"])
    evp.add_argument("--labels", help="default: eval/labels")
    evp.add_argument("--split", default="test", choices=["test", "dev", "all"], help="field labels to use")
    evp.add_argument("--catalogue", help="for the projection backtest; default: config/entries.yaml")
    evp.add_argument("-o", "--out", help="write the markdown report here, e.g. eval/reports/2027-01.md")
    evp.set_defaults(func=cmd_eval)
    dp = sub.add_parser("doctor", help="check config, settings, database and OCR (read-only)")
    dp.add_argument("--db")
    dp.set_defaults(func=cmd_doctor)
    ttp = sub.add_parser("telegram-test", help="check the bot token and send a test message")
    ttp.add_argument("--channel", action="store_true", help="also post the test message to the channel")
    ttp.set_defaults(func=cmd_telegram_test)
    bkp = sub.add_parser("backup", help="online copy of the database, integrity-checked")
    bkp.add_argument("--db")
    bkp.add_argument("--dir", help="default: <db folder>/backups")
    bkp.add_argument("--keep", type=int, default=14, help="newest copies to keep")
    bkp.set_defaults(func=cmd_backup)
    up = sub.add_parser("usage", help="bot users, retention and command counts (no personal data)")
    up.add_argument("--days", type=int, default=7)
    up.add_argument("--db")
    up.set_defaults(func=cmd_usage)
    alp = sub.add_parser("alerts", help="label sent alerts by hand; change-detection precision")
    alp.add_argument("action", choices=["list", "label", "report"])
    alp.add_argument("item_id", nargs="?", type=int)
    alp.add_argument("label", nargs="?", choices=["real", "duplicate", "cosmetic"])
    alp.add_argument("--note")
    alp.add_argument("--days", type=int, default=7, help="list/report window; 0 = all time")
    alp.add_argument("--db")
    alp.set_defaults(func=cmd_alerts)
    rcp = sub.add_parser("recall", help="share of Employment News defence notices Vardi also caught")
    rcp.add_argument("--days", type=int, default=90, help="0 = all time")
    rcp.add_argument("--db")
    rcp.set_defaults(func=cmd_recall)
    lp = sub.add_parser("latency", help="alert latency and lead/lag against other channels")
    lp.add_argument("--db")
    lp.set_defaults(func=cmd_latency)
    cop = sub.add_parser("competitor", help="log when another channel posted a notice (for latency)")
    cop.add_argument("channel", help="e.g. @somechannel")
    cop.add_argument("item_id", type=int, help="Vardi item id (shown as /doc <id> in alerts)")
    cop.add_argument("posted_at", help='"YYYY-MM-DD HH:MM" in IST')
    cop.add_argument("--note")
    cop.add_argument("--db")
    cop.set_defaults(func=cmd_competitor)
    wp = sub.add_parser("worker")
    wp.add_argument("--db")
    wp.set_defaults(func=cmd_worker)
    args = p.parse_args(argv)
    try:
        return args.func(args)
    except (FetchError, KeyError) as exc:
        _print(f"error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
