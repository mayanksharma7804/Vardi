"""HTTP API (FastAPI): calendar feeds. Runs on 127.0.0.1:8010 behind Caddy (never port 8000).

- ``/calendar/all.ics``       every tracked deadline, no personal data
- ``/calendar/<token>.ics``   deadlines of the exams one user follows; the token is the
                              only credential, so unknown tokens get a plain 404
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from vardi.db.models import Fact
from vardi.exams.lifecycle import family_of, load_lifecycles
from vardi.notify.ics import EVENT_FIELDS, build_calendar
from vardi.users.store import subscriptions, user_for_calendar_token

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8010
PAST_DAYS = 30  # keep recently passed deadlines so a corrigendum shift stays visible
HEADERS = {"Cache-Control": "private, max-age=900", "X-Robots-Tag": "noindex, nofollow"}


def calendar_exam_keys(session: Session, today: date, families: set[str] | None = None) -> list[str]:
    """Exam cycles with a current deadline fact not older than PAST_DAYS (optionally per family)."""
    lifecycles = load_lifecycles()
    keys: set[str] = set()
    facts = session.scalars(select(Fact).where(Fact.field.in_(list(EVENT_FIELDS)),
                                               Fact.superseded_by.is_(None)))
    for f in facts:
        if date.fromisoformat(json.loads(f.value)) < today - timedelta(days=PAST_DAYS):
            continue
        if families is not None and family_of(f.exam_key, lifecycles).id not in families:
            continue
        keys.add(f.exam_key)
    return sorted(keys)


def _ics(body: str) -> Response:
    return Response(body, media_type="text/calendar", headers=HEADERS)


def create_app(make_session: sessionmaker, *, today: Callable[[], date] = date.today) -> FastAPI:
    app = FastAPI(title="Vardi API (unofficial)", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/calendar/all.ics")
    def public_calendar() -> Response:
        with make_session() as s:
            keys = calendar_exam_keys(s, today())
            return _ics(build_calendar(s, keys, name="Vardi: defence deadlines (unofficial)"))

    @app.get("/calendar/{token}.ics")
    def private_calendar(token: str) -> Response:
        with make_session() as s:
            uid = user_for_calendar_token(s, token)
            if uid is None:
                raise HTTPException(status_code=404)
            keys = calendar_exam_keys(s, today(), set(subscriptions(s, uid)))
            return _ics(build_calendar(s, keys, name="Vardi: my deadlines (unofficial)"))

    return app
