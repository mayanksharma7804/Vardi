"""Hand labels for sent alerts and change-detection precision."""

from datetime import UTC, datetime, timedelta

import pytest

from vardi.cli import main
from vardi.db.models import Item, Outbox, SourceState, init_db, make_engine
from vardi.eval.alerts import (
    render_precision,
    render_unlabelled,
    sent_alerts,
    set_label,
    since_days,
)

T0 = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)


def _fill(s):
    s.add(SourceState(id="afcat", status="ok"))
    s.flush()
    for iid in (1, 2, 3, 4):
        s.add(Item(id=iid, source_id="afcat", key=f"k{iid}", title_raw=f"Notice {iid}", title_norm=f"notice {iid}",
                   type="notification", type_conf=0.9, first_seen_at=T0))
    s.flush()
    for iid in (1, 2, 3):
        s.add(Outbox(idempotency_key=f"item:{iid}:channel", chat_id="@v", kind="item", text="x", item_id=iid,
                     sent_at=T0 + timedelta(minutes=iid)))
    s.add(Outbox(idempotency_key="item:4:channel", chat_id="@v", kind="item", text="x", item_id=4))  # unsent
    s.add(Outbox(idempotency_key="item:1:user:9", chat_id="9", kind="item_dm", text="x", item_id=1,
                 sent_at=T0))  # a DM is not a channel alert
    s.flush()


def test_label_and_precision():
    s = init_db(make_engine(":memory:"))()
    _fill(s)
    assert [a.item_id for a in sent_alerts(s)] == [1, 2, 3]
    set_label(s, 1, "real")
    set_label(s, 2, "cosmetic", "title tweak")
    set_label(s, 2, "duplicate")  # relabel
    with pytest.raises(ValueError, match="one of"):
        set_label(s, 3, "maybe")
    with pytest.raises(ValueError, match="no sent channel alert"):
        set_label(s, 4, "real")
    alerts = sent_alerts(s)
    assert [a.label for a in alerts] == ["real", "duplicate", None]
    assert "1 alert(s) to label" in render_unlabelled(alerts) and "Notice 3" in render_unlabelled(alerts)
    assert "| 3 | 2 | 1 | 1 | 0 | 50.0% |" in render_precision(alerts, 7)
    assert sent_alerts(s, since=since_days(1, T0 + timedelta(days=5))) == []
    assert "No labelled alerts yet" in render_precision([], None)


def test_cli_alerts(tmp_path, capsys):
    db = tmp_path / "v.db"
    s = init_db(make_engine(db))()
    _fill(s)
    s.commit()
    s.close()
    assert main(["alerts", "label", "1", "real", "--db", str(db)]) == 0
    assert main(["alerts", "label", "4", "real", "--db", str(db)]) == 2
    assert main(["alerts", "label", "--db", str(db)]) == 2
    capsys.readouterr()
    assert main(["alerts", "report", "--days", "0", "--db", str(db)]) == 0
    assert "| 3 | 1 | 1 | 0 | 0 | 100.0% |" in capsys.readouterr().out
    assert main(["alerts", "list", "--days", "0", "--db", str(db)]) == 0
    assert "2 alert(s) to label" in capsys.readouterr().out
