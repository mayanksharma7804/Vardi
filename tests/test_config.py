import pytest
from pydantic import ValidationError

from vardi.config import Source, load_sources


def test_sources_yaml_loads_and_ids_unique():
    sources = load_sources()
    assert len(sources) >= 10
    assert len({s.id for s in sources}) == len(sources)
    for s in sources:
        assert s.host in s.allowed_hosts


def test_allowed_hosts_must_contain_url_host():
    with pytest.raises(ValidationError):
        Source(id="x", name="x", category="army", url="https://a.gov.in/", allowed_hosts=["b.gov.in"])


def test_css_parser_requires_selectors():
    with pytest.raises(ValidationError):
        Source(id="x", name="x", category="army", url="https://a.gov.in/", parser="css")


def test_bad_id_rejected():
    with pytest.raises(ValidationError):
        Source(id="Bad Id", name="x", category="army", url="https://a.gov.in/")
