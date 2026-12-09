"""Golden tests: parse saved real pages from official sites.

Fixtures are saved once with ``vardi snapshot <id>`` so tests never hit the network.
If a site changes layout, refresh the fixture and update the expectations here.
"""

from pathlib import Path

import pytest

from vardi.classify.rules import DocType, classify
from vardi.config import get_source
from vardi.parse.parsers import parse_page

FIXTURES = Path(__file__).parent / "fixtures" / "html"


def _latest(source_id: str) -> Path:
    files = sorted((FIXTURES / source_id).glob("*.html"))
    if not files:
        pytest.skip(f"no fixture for {source_id}")
    return files[-1]


def test_navy_golden():
    src = get_source("navy")
    res = parse_page(_latest("navy").read_text("utf-8"), src.url, src)
    assert len(res.items) >= 5
    assert all(it.url and "joinindiannavy.gov.in" in it.url for it in res.items)
    by_type = {}
    for it in res.items:
        by_type.setdefault(classify(it.title).type, []).append(it.title)
    assert any("B.Tech" in t for t in by_type.get(DocType.CORRIGENDUM, []))  # "window ... extended upto"
    assert by_type.get(DocType.NOTIFICATION)
    # joining instructions are issued on individual accounts (no public list)
    assert any("Joining instructions" in t for t in by_type.get(DocType.FINAL_SELECTION, []))
