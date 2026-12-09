"""`/check` domain verdicts and scam red flags. Nothing here touches the network."""

import pytest

from vardi.check.domain import DomainVerdict, Verdict, check_domain, official_hosts
from vardi.check.scam import check_text, find_links, red_flags
from vardi.config import load_sources

HOSTS = official_hosts(load_sources())


@pytest.mark.parametrize(("raw", "verdict"), [
    ("https://joinindianarmy.nic.in/Authentication.aspx", Verdict.OFFICIAL),
    ("joinindiannavy.gov.in", Verdict.OFFICIAL),  # www. variant of a tracked host
    ("https://www.upsc.gov.in/whats-new", Verdict.OFFICIAL),
    ("https://AFCAT.cdac.in./", Verdict.OFFICIAL),  # case and trailing dot
    ("https://mod.gov.in/", Verdict.GOVERNMENT),
    ("https://joinindianarmy.gov.in/", Verdict.GOVERNMENT),
    ("https://joinindianarmy-nic.in/apply", Verdict.LIKELY_FAKE),
    ("http://joinindianarmy.nic.in.verify-now.xyz/", Verdict.LIKELY_FAKE),
    ("https://jo1nindiannavy.com/", Verdict.LIKELY_FAKE),  # digit 1 for i
    ("https://upsc-gov.online/form", Verdict.LIKELY_FAKE),
    ("https://afcat-registration.in/", Verdict.LIKELY_FAKE),
    ("https://bit.ly/3xYz", Verdict.SHORTENER),
    ("https://example.com/", Verdict.UNKNOWN),
    ("https://cdac.in/", Verdict.UNKNOWN),  # parent domain is not allowlisted
])
def test_domain_verdicts(raw, verdict):
    assert check_domain(raw, HOSTS).verdict == verdict


def test_homoglyph_punycode_host():
    # "joinindiаnarmy" with a Cyrillic 'а', as it would arrive in punycode form
    host = "joinindiаnarmy.nic.in".encode("idna").decode("ascii")
    assert host.startswith("xn--")
    v = check_domain(f"https://{host}/", HOSTS)
    assert v.verdict == Verdict.LIKELY_FAKE
    assert any("look-alike letters" in r for r in v.reasons)


def test_userinfo_trick_uses_real_host():
    v = check_domain("https://joinindianarmy.nic.in@evil-site.xyz/login", HOSTS)
    assert v.host == "evil-site.xyz"
    assert v.verdict != Verdict.OFFICIAL
    assert any("'@'" in r for r in v.reasons)


def test_raw_ip_is_not_official():
    v = check_domain("http://103.21.4.9/afcat", HOSTS)
    assert v.verdict == Verdict.UNKNOWN
    assert "raw IP" in v.reasons[0]


def test_messages_never_claim_certainty():
    for verdict in Verdict:
        msg = DomainVerdict("", "", verdict).message.lower()
        assert "100%" not in msg and "genuine" not in msg


SCAM = """Indian Army Bharti 2027 — guaranteed selection!
Registration fee Rs 2500 pay on 98765 43210 or UPI armyhelp@ybl.
Contact on WhatsApp, mail recruit.cell@gmail.com
Apply: https://joinindianarmy-nic.in/apply  details bit.ly/arm27"""


def test_scam_message_flags():
    codes = {f.code for f in red_flags(SCAM)}
    assert codes == {"guarantee", "pay_phone", "upi_id", "whatsapp", "personal_email"}
    report = check_text(SCAM, HOSTS)
    verdicts = {d.host: d.verdict for d in report.domains}
    assert verdicts == {"joinindianarmy-nic.in": Verdict.LIKELY_FAKE, "bit.ly": Verdict.SHORTENER}
    assert report.risky
    assert "Red flags" in report.summary()


def test_clean_official_message():
    text = ("AFCAT 01/2027 notification is out. Apply only at https://afcat.cdac.in/AFCAT/ "
            "before 30 Dec 2026. Fee is paid online on the portal.")
    report = check_text(text, HOSTS)
    assert not report.flags
    assert [d.verdict for d in report.domains] == [Verdict.OFFICIAL]
    assert not report.risky


def test_find_links_skips_email_domains():
    assert find_links("write to someone@gmail.com or see www.upsc.gov.in.") == ["www.upsc.gov.in"]
