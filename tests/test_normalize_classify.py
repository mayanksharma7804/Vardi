import pytest

from vardi.classify.rules import DocType, classify
from vardi.detect.normalize import ParsedItem, canonical_url, normalize_title


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("  AFCAT 01/2027 Notification   NEW! ", "AFCAT 01/2027 Notification"),
        ("Result of CDS (I) 2026 (new)", "Result of CDS (I) 2026"),
        ("Ｆｕｌｌｗｉｄｔｈ  text", "Fullwidth text"),
        ("- Admit Card for NDA -", "Admit Card for NDA"),
    ],
)
def test_normalize_title(raw, expected):
    assert normalize_title(raw) == expected


def test_canonical_url_strips_noise_and_resolves_relative():
    url = canonical_url("../docs/a.pdf?utm_source=x&b=2&a=1#page=3", "https://WWW.Example.gov.in/x/y/")
    assert url == "https://www.example.gov.in/x/docs/a.pdf?a=1&b=2"


def test_canonical_url_drops_jsessionid_and_default_port():
    assert canonical_url("https://a.gov.in:443/p;jsessionid=XYZ/f.pdf") == "https://a.gov.in/p/f.pdf"


def test_item_key_prefers_url_and_ignores_badges():
    a = ParsedItem("AFCAT Notification NEW!", "https://afcat.cdac.in/a.pdf")
    b = ParsedItem("AFCAT Notification", "https://afcat.cdac.in/a.pdf")
    assert a.key == b.key
    c = ParsedItem("Some notice NEW", None, "05.01.2027")
    d = ParsedItem("some notice", None, "05.01.2027")
    assert c.key == d.key
    assert ParsedItem("x", "javascript:void(0)").key == ParsedItem("x", "javascript:foo()").key


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Corrigendum: Extension of last date for AFCAT 01/2027", DocType.CORRIGENDUM),
        ("Last date of online application extended to 06 Jan 2027", DocType.CORRIGENDUM),
        ("Online application window for 10+2 B.Tech Cadet entry is extended upto 29 Jun 26", DocType.CORRIGENDUM),
        ("Marks of Recommended Candidates: CDS (II) 2025", DocType.MARKS),
        ("Cut-off Marks NDA & NA (II) 2025", DocType.CUTOFF),
        ("List of selected candidates to join AFA for courses commencing Jun 2026", DocType.FINAL_SELECTION),
        ("Final Result: Combined Defence Services Examination (II) 2025", DocType.FINAL_RESULT),
        ("Merit list TGC-144 (Jan 2027 course)", DocType.FINAL_RESULT),
        ("Written Result: NDA & NA Examination (I) 2026", DocType.WRITTEN_RESULT),
        ("AFCAT 01/2026 Result", DocType.WRITTEN_RESULT),
        ("SSB interview dates for TES-55", DocType.SSB_CALLUP),
        ("e-Admit Card: CDS (I) 2027", DocType.ADMIT_CARD),
        ("Answer key for Agniveervayu Intake 01/2027", DocType.ANSWER_KEY),
        ("Notification: Indian Navy 10+2 B.Tech Cadet Entry Scheme Jan 2027", DocType.NOTIFICATION),
        ("Recruitment of Constable (GD) 2027", DocType.NOTIFICATION),
        ("सीडीएस परीक्षा का शुद्धिपत्र", DocType.CORRIGENDUM),
        ("लिखित परीक्षा का परिणाम", DocType.WRITTEN_RESULT),
        ("प्रवेश पत्र डाउनलोड करें", DocType.ADMIT_CARD),
        ("भर्ती अधिसूचना 2027", DocType.NOTIFICATION),
        ("Photo gallery", DocType.OTHER),
    ],
)
def test_classify(title, expected):
    assert classify(title).type == expected


def test_classify_confidence_levels():
    assert classify("Admit Card for NDA").confidence == 0.9
    assert classify("Result").confidence == 0.6
    assert classify("Contact us").confidence < 0.5
