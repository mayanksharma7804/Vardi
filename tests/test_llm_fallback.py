"""Optional LLM fallback: answers count only when the quote and value verify."""

import json
from datetime import date

from vardi.extract.fields import extract_fields
from vardi.extract.llm_fallback import (
    LlmAnswer,
    build_prompt,
    fill_missing,
    parse_answers,
    verify,
)

# The rules miss these: no "last date" anchor, and an unusual DOB phrasing.
PAGES = [
    "AFCAT 01/2027 (test document)\nThe portal for online registration will be available "
    "from 01 Dec 2026 and candidates may apply till 30 Dec 2026 (2359 hrs).",
    "Age: candidates should have been born between 02 Jan 2004 and 01 Jan 2008 (both dates inclusive).\n"
    "Examination fee of Rs 550 is payable online. Date of exam: 22 Feb 2027.",
]


class Fake:
    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def ask(self, prompt):
        self.prompts.append(prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer if isinstance(self.answer, str) else json.dumps(self.answer)


def _a(field, value, quote, page=None):
    return LlmAnswer(field, value, quote, page)


def test_verified_answer_is_accepted_with_its_quote_as_evidence():
    e = verify(_a("apply_end", "2026-12-30", "candidates may apply till 30 Dec 2026", 1), PAGES)
    assert (e.value, e.page, e.method, e.confidence) == (date(2026, 12, 30), 1, "llm:verified", 0.8)
    assert e.snippet == "candidates may apply till 30 Dec 2026"


def test_quote_not_in_pdf_value_mismatch_or_no_keyword_are_dropped():
    assert verify(_a("apply_end", "2026-12-31", "candidates may apply till 31 Dec 2026"), PAGES) is None
    assert verify(_a("apply_end", "2026-12-31", "candidates may apply till 30 Dec 2026"), PAGES) is None
    assert verify(_a("apply_end", "2026-12-01", "will be available from 01 Dec 2026"), PAGES) is None
    assert verify(_a("fee", "500", "Examination fee of Rs 550 is payable online"), PAGES) is None
    assert verify(_a("fee", "550", "Rs 550"), PAGES) is None  # too short to be evidence
    assert verify(_a("exam_date", "not a date", "Date of exam: 22 Feb 2027"), PAGES) is None


def test_wrong_page_number_and_spacing_are_forgiven():
    e = verify(_a("dob_window", ["2004-01-02", "2008-01-01"],
                  "born  between 02 Jan 2004\nand 01 Jan 2008", 1), PAGES)
    assert e.value == (date(2004, 1, 2), date(2008, 1, 1)) and e.page == 2
    assert verify(_a("dob_window", "2004-01-02/2008-01-01", "born between 02 Jan 2004 and 01 Jan 2008"),
                  PAGES).value == (date(2004, 1, 2), date(2008, 1, 1))


def test_parse_answers_is_tolerant():
    raw = '```json\n[{"field": "fee", "value": 550, "quote": "q", "page": 2},' \
          ' {"field": "salary", "value": 1, "quote": "q"}, {"field": "fee"}, "junk",' \
          ' {"field": "exam_date", "value": "2027-02-22", "quote": "q", "page": true}]\n```'
    got = parse_answers(raw)
    assert [(a.field, a.page) for a in got] == [("fee", 2), ("exam_date", None)]
    assert parse_answers('{"fields": [{"field": "fee", "value": 1, "quote": "q"}]}')[0].field == "fee"
    assert parse_answers("sorry, I cannot help") == [] and parse_answers("{}") == []


def test_fill_missing_asks_only_for_missing_fields_and_keeps_verified():
    result = extract_fields(PAGES)
    assert "apply_end" not in result.shown_fields()
    already = set(result.shown_fields())
    fake = Fake([
        {"field": "apply_end", "value": "2026-12-30", "quote": "candidates may apply till 30 Dec 2026", "page": 1},
        {"field": "apply_start", "value": "2026-12-02", "quote": "available from 01 Dec 2026"},  # wrong value
    ])
    filled = fill_missing(result, PAGES, fake)
    assert filled == ["apply_end"]
    assert result.shown_fields()["apply_end"].method == "llm:verified"
    prompt = fake.prompts[0]
    assert '"apply_end"' in prompt and "--- page 2 ---" in prompt
    assert not any(f'"{f}":' in prompt for f in already)


def test_fill_missing_survives_provider_errors_and_skips_when_complete():
    result = extract_fields(PAGES)
    before = dict(result.fields)
    assert fill_missing(result, PAGES, Fake(RuntimeError("quota"))) == []
    assert fill_missing(result, PAGES, Fake("not json")) == []
    assert result.fields == before
    done = Fake([])
    for f in ("apply_start", "apply_end", "exam_date", "dob_window", "fee"):
        result.fields[f] = verify(_a("fee", 550, "Examination fee of Rs 550 is payable online"), PAGES)
    assert fill_missing(result, PAGES, done) == [] and done.prompts == []


def test_sanity_checks_still_apply_to_llm_answers():
    pages = ["Applications close on 10 Jan 2027.",
             "The written test will be held on 05 Jan 2027 at centres."]
    result = extract_fields(pages)
    fake = Fake([{"field": "exam_date", "value": "2027-01-05",
                  "quote": "The written test will be held on 05 Jan 2027"}])
    result.fields.pop("exam_date", None)
    assert fill_missing(result, pages, fake) == []  # exam before the closing date: downgraded


def test_prompt_is_capped():
    big = ["x" * 20_000, "y" * 20_000]
    assert "--- page 2 ---" not in build_prompt(["fee"], big)


def test_eval_compares_rules_with_rules_plus_llm():
    from vardi.eval.fields import LabelledDoc, evaluate_fields

    doc = LabelledDoc("till", PAGES, {"apply_end": date(2026, 12, 30), "fee": 550})
    plain = evaluate_fields([doc])
    assert plain.llm is None and "LLM fallback" not in plain.markdown()
    fake = Fake([{"field": "apply_end", "value": "2026-12-30", "quote": "may apply till 30 Dec 2026"}])
    report = evaluate_fields([doc], asker=fake)
    assert plain.vardi["apply_end"].coverage == 0.0
    assert report.llm["apply_end"].coverage == 1.0 and report.llm["apply_end"].wrong == 0
    assert "| apply_end | 0.0% | 100.0% | 100.0% | 0 |" in report.markdown()
