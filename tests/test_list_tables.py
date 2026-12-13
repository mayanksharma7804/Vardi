"""Reading result lists from ruled PDF tables, with header-based column mapping."""

from pdfgen import make_pdf, make_table_pdf

from vardi.lists.rows import extract_rows
from vardi.lists.tables import (
    PageTable,
    best_result,
    classify_header,
    extract_tables,
    map_columns,
    rows_from_tables,
)

HEADER = ["S.No", "Name of Candidate", "Roll No", "Date of Birth", "Total Marks"]
WIDTHS = [40, 160, 80, 90, 70]


def test_header_cells_english_and_hindi():
    assert classify_header("Roll No.") == "roll"
    assert classify_header("अनुक्रमांक") == "roll"
    assert classify_header("Name of the Candidate") == "name"
    assert classify_header("उम्मीदवार का नाम") == "name"
    assert classify_header("Father's Name") == "father"
    assert classify_header("D.O.B") == "dob"
    assert classify_header("जन्म तिथि") == "dob"
    assert classify_header("Sl. No.") == "serial"
    assert classify_header("Total\nMarks") == "total"
    assert classify_header("Category") is None
    assert classify_header(None) is None


def test_map_columns_needs_roll_and_one_more():
    assert map_columns(HEADER) == {"serial": 0, "name": 1, "roll": 2, "dob": 3, "total": 4}
    assert map_columns(["Roll No", "Father's Name"]) is None
    assert map_columns(["Name", "Total"]) is None
    assert map_columns(["1", "RAHUL", "2501234"]) is None


def test_name_before_roll_dob_dropped_and_continuation_page():
    pdf = make_table_pdf([
        (["AFCAT 02/2025 MERIT LIST", "Total: 3"],
         [HEADER, ["1", "RAHUL KUMAR", "2501234", "05/01/2003", "312.5"],
          ["2", "PRIYA SHARMA", "2501240", "11/09/2002", "301"]]),
        (["(continued)"], [["3", "D'SOUZA ANIL", "2501301", "01/02/2003", "299"]]),
    ], WIDTHS)
    tables = extract_tables(pdf)
    res = rows_from_tables(tables, heading_text="AFCAT 02/2025 MERIT LIST\nTotal: 3")
    assert res.status == "ok", res.problems
    assert [(r.serial, r.roll, r.name, r.numbers, r.page) for r in res.rows] == [
        (1, "2501234", "RAHUL KUMAR", (312.5,), 1),
        (2, "2501240", "PRIYA SHARMA", (301.0,), 1),
        (3, "2501301", "D'SOUZA ANIL", (299.0,), 2),
    ]
    assert res.dob_dropped == 3
    assert all("2003" not in r.name and 2003.0 not in r.numbers for r in res.rows)


def test_wrapped_name_cell_and_skipped_rows():
    t = PageTable(1, [
        ["Merit list: courses commencing Jan 2027", None, None],
        ["Roll No", "Name", "Rank"],
        ["Army candidates", None, None],
        ["2501234", "RAHUL\nKUMAR SINGH", "1"],
        ["Roll No", "Name", "Rank"],          # repeated header
        ["2501240", "", "2"],                 # no name: skipped
    ])
    res = rows_from_tables([t])
    assert [(r.roll, r.name, r.numbers) for r in res.rows] == [("2501234", "RAHUL KUMAR SINGH", (1.0,))]


def test_unrelated_tables_and_stated_total_mismatch():
    fee = PageTable(1, [["Category", "Fee"], ["General", "550"]])
    assert rows_from_tables([fee]).problems == ["no rows recognised"]
    lst = PageTable(1, [["Roll No", "Name"], ["2501234", "RAHUL"]])
    res = rows_from_tables([lst], heading_text="2 candidates")
    assert res.status == "partial" and "says 2" in res.problems[0]


def test_best_result_prefers_clean_then_more_rows():
    text_res = extract_rows(["Total: 2\n1 2501234 RAHUL KUMAR 312"])  # one row: partial
    table = rows_from_tables([PageTable(1, [["S.No", "Roll No", "Name"],
                                            ["1", "2501234", "RAHUL KUMAR"],
                                            ["2", "2501240", "PRIYA"]])])
    best = best_result(text_res, table)
    assert best is not table and len(best.rows) == 2 and best.stated_total == 2 and best.status == "ok"
    assert best_result(text_res, None) is text_res
    assert best_result(text_res, rows_from_tables([])) is text_res


def test_no_tables_in_plain_or_broken_pdf():
    assert extract_tables(make_pdf([["1 2501234 RAHUL KUMAR"]])) == []
    assert extract_tables(b"%PDF-1.4 garbage") == []


def test_read_list_says_which_reader_won_and_eval_reports_it():
    from vardi.eval.lists import GoldRow, LabelledList, evaluate_lists
    from vardi.lists.tables import read_list

    pages = ["MERIT LIST - 2 candidates\n1 RAHUL KUMAR 2501234 312\n2 PRIYA 2501240 301"]
    tables = [PageTable(1, [["S.No", "Name", "Roll No", "Total"],
                            ["1", "RAHUL KUMAR", "2501234", "312"], ["2", "PRIYA", "2501240", "301"]])]
    res, reader = read_list(pages, tables)
    assert reader == "table" and res.status == "ok" and res.stated_total == 2
    assert read_list(pages, [])[1] == "text"

    gold = [GoldRow("2501234", "Rahul Kumar", 1), GoldRow("2501240", "Priya", 1)]
    report = evaluate_lists([LabelledList("t", pages, gold, tables=tables)])
    s = report.lists[0]
    assert (s.reader, s.precision, s.recall, s.names_exact, s.count_check) == ("table", 1.0, 1.0, 2, "pass")
    assert "| Reader |" in report.markdown() and "| table |" in report.markdown()
