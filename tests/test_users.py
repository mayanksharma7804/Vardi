"""User data: subscriptions, profile round-trip, watched rolls, /mydata, /deleteme."""

from datetime import date

import pytest
from sqlalchemy import func, select

from vardi.catalog.attempts import CpssStatus, Profile
from vardi.db.models import Outbox, Subscription, User, UserProfile, UserRoll, init_db, make_engine
from vardi.notify.outbox import enqueue
from vardi.users.store import (
    UserInputError,
    delete_user,
    load_profile,
    my_data,
    rolls_for_exam,
    save_profile,
    subscribe,
    subscribers,
    subscriptions,
    unsubscribe,
    watch_roll,
)

UID = 555000111


def _session():
    return init_db(make_engine(":memory:"))()


def test_subscriptions():
    s = _session()
    assert subscribe(s, UID, "AFCAT ")
    assert not subscribe(s, UID, "afcat")  # already subscribed
    assert subscribe(s, UID, "navy-btech")
    subscribe(s, 42, "afcat")
    assert subscriptions(s, UID) == ["afcat", "navy-btech"]
    assert subscribers(s, "afcat") == [42, UID]
    assert unsubscribe(s, UID, "afcat") and not unsubscribe(s, UID, "afcat")
    with pytest.raises(UserInputError, match="Unknown exam"):
        subscribe(s, UID, "not-an-exam")


def test_profile_round_trip():
    s = _session()
    p = Profile(dob=date(2004, 5, 1), gender="female", qualifications=frozenset({"12th_pcm"}),
                expected={"graduate": date(2027, 6, 30)}, cpss=CpssStatus.CLEARED)
    save_profile(s, UID, p)
    assert load_profile(s, UID) == p
    save_profile(s, UID, Profile(dob=date(2004, 5, 1), gender="female", married=True))
    assert load_profile(s, UID).married and load_profile(s, UID).expected == {}
    assert load_profile(s, 1) is None


def test_watch_roll_validates_and_replaces():
    s = _session()
    watch_roll(s, UID, "afcat-2027-1", " 2701234 ")
    watch_roll(s, UID, "afcat-2027-1", "2709999")  # same exam: replaced, not added
    watch_roll(s, 42, "afcat-2027-1", "IN/45-2201")
    assert rolls_for_exam(s, "afcat-2027-1") == [(42, "IN/45-2201"), (UID, "2709999")]
    for bad in ["12", "12345678901234567890X", "1234; DROP", "रोल1234"]:
        with pytest.raises(UserInputError):
            watch_roll(s, UID, "cds-2027-1", bad)


def test_mydata_shows_everything_stored():
    s = _session()
    subscribe(s, UID, "cds")
    save_profile(s, UID, Profile(dob=date(2003, 1, 9), gender="male",
                                 qualifications=frozenset({"graduate"})))
    watch_roll(s, UID, "cds-2027-1", "0801234")
    text = my_data(s, UID).render()
    for expected in ["cds", "DOB 09 Jan 2003", "male", "unmarried", "graduate", "cds-2027-1 → 0801234",
                     "/deleteme"]:
        assert expected in text


def test_deleteme_removes_every_row():
    s = _session()
    subscribe(s, UID, "cds")
    subscribe(s, 42, "cds")
    save_profile(s, UID, Profile(dob=date(2003, 1, 9), gender="male"))
    watch_roll(s, UID, "cds-2027-1", "0801234")
    enqueue(s, key="dm1", chat_id=str(UID), kind="roll", text="Roll 0801234 found")
    enqueue(s, key="dm2", chat_id="42", kind="item", text="other user")
    s.flush()

    assert delete_user(s, UID) == 5
    for model, col in [(Subscription, Subscription.user_id), (UserProfile, UserProfile.user_id),
                       (UserRoll, UserRoll.user_id), (User, User.id)]:
        assert s.scalar(select(func.count()).select_from(model).where(col == UID)) == 0
    assert [m.chat_id for m in s.scalars(select(Outbox))] == ["42"]
    assert subscribers(s, "cds") == [42]
    assert delete_user(s, UID) == 0  # idempotent


def test_new_item_is_dmed_to_family_subscribers_only():
    from vardi.config import Source
    from vardi.db.models import Item, SourceState
    from vardi.pipeline import CycleResult
    from vardi.settings import Settings
    from vardi.worker import queue_alerts

    s = _session()
    subscribe(s, UID, "navy-btech")
    subscribe(s, 42, "afcat")
    for sid in ("navy", "employment-news"):
        s.add(SourceState(id=sid))
    s.flush()
    item = Item(source_id="navy", key="k1", url="https://x.test/1.pdf", title_raw="10+2 B.Tech Jul 2027 notification",
                title_norm="10+2 b.tech jul 2027 notification", type="notification", type_conf=0.9,
                exam_key="navy-btech-2027-jul")
    s.add(item)
    s.flush()
    navy = Source(id="navy", name="Navy", category="navy", url="https://www.joinindiannavy.gov.in/")
    settings = Settings(bot_token="T", channel_id="@ch")

    assert queue_alerts(s, CycleResult("navy", "ok", [item]), navy, settings) == 2
    assert {m.chat_id for m in s.scalars(select(Outbox))} == {"@ch", str(UID)}
    # second run: idempotent
    assert queue_alerts(s, CycleResult("navy", "ok", [item]), navy, settings) == 0

    # cross-check sources never alert anyone
    en = Source(id="employment-news", name="EN", category="other", url="https://www.employmentnews.gov.in/")
    assert queue_alerts(s, CycleResult("employment-news", "ok", [item]), en, settings) == 0
