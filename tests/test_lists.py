"""List extraction on synthetic lists (names are made up)."""

from pdfgen import make_pdf

from vardi.docs.text import extract_text
from vardi.lists.rows import extract_rows, find_roll

HEADER = "Merit list for courses commencing Jun 2026 (test document) - 5 candidates"
LIST = [
    HEADER,
    "S.No  Roll No   Name                 Written  SSB  Total",
    "1  0801234  TEST CANDIDATE ONE        201  250  451",
    "2  0801299  TEST CANDIDATE TWO        198  249  447",
    "3. 0805551  A. B. SAMPLE              190  240  430",
    "4  0807777  D'SOUZA TEST-NAME         188  239  427",
    "5  0809999  LAST ROW PERSON           180  238  418",
]


def test_rows_and_validators_ok():
    res = extract_rows(["\n".join(LIST)])
    assert res.status == "ok" and res.stated_total == 5
    assert [r.roll for r in res.rows] == ["0801234", "0801299", "0805551", "0807777", "0809999"]
    assert res.rows[2].name == "A. B. SAMPLE" and res.rows[3].name == "D'SOUZA TEST-NAME"
    assert res.rows[0].numbers == (201.0, 250.0, 451.0)


def test_count_mismatch_marks_partial():
    res = extract_rows(["\n".join(LIST[:-1])])  # one row lost
    assert res.status == "partial"
    assert any("parsed 4 rows but the list says 5" in p for p in res.problems)


def test_serial_gap_and_duplicates_detected():
    rows = [HEADER.replace("5 candidates", "4 candidates"), LIST[2], LIST[3], LIST[5],
            "5  0801234  DUPLICATE ROLL  100  100  200"]
    res = extract_rows(["\n".join(rows)])
    assert any("not continuous" in p for p in res.problems)
    assert any("duplicate" in p for p in res.problems)


def test_dob_column_is_dropped():
    page = "\n".join([
        "Marks of recommended candidates (test document) - 2 candidates",
        "1  0801234  TEST CANDIDATE ONE  451  14.05.2004",
        "2  0801299  TEST CANDIDATE TWO  447  02/11/2003",
    ])
    res = extract_rows([page])
    assert res.dob_dropped == 2
    assert all(r.numbers in {(451.0,), (447.0,)} for r in res.rows)
    assert "2004" not in repr(res.rows) and "2003" not in repr(res.rows)


def test_find_roll_messages():
    res = extract_rows(["\n".join(LIST)])
    hit = find_roll(res, "0805551", "the test merit list")
    assert hit.found and "page 1" in hit.message and "S.No 3" in hit.message
    miss = find_roll(res, "0800000", "the test merit list")
    assert not miss.found and "check the official PDF" in miss.message
    assert "fail" not in miss.message.lower()
    partial = extract_rows(["\n".join(LIST[:-1])])
    assert "partly read" in find_roll(partial, "0801234", "x").message


def test_rows_across_pdf_pages():
    pdf = make_pdf([LIST[:4], LIST[4:]])
    doc = extract_text(pdf)
    res = extract_rows(doc.texts())
    assert res.status == "ok" and len(res.rows) == 5
    assert res.rows[-1].page == 2
