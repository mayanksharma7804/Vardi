# Evaluation labels

`vardi eval` scores Vardi against labels in this folder and prints a markdown report
(`vardi eval all -o eval/reports/<date>.md` saves it).

## The one rule: label by hand, from the official PDF

Do not run Vardi first and correct its output. A pre-filled label inherits the
extractor's mistakes, and the numbers become meaningless. Open the PDF, read it, and type
what it says.

Official PDFs are not committed (`*.pdf` is git-ignored here). Each label records the
PDF's `sha256` and `source_url`, so anyone can download the same file and check it.

## titles.csv: classification (target: about 300 titles)

```
title,type
"AFCAT 01/2027 Notification",notification
"Corrigendum - extension of last date for AFCAT 01/2027",corrigendum
```

Copy the titles exactly as the official sites show them. `type` is one of:
`notification`, `corrigendum`, `admit_card`, `answer_key`, `written_result`,
`ssb_callup`, `final_result`, `marks_recommended`, `cutoff`, `final_selection`, `other`.

## fields/: dates, DOB window and fee (target: 60–100 PDFs)

Use one JSON file per PDF. Copy `_example.json.txt` to `<name>.json` and put the PDF
next to it, or give only its `sha256` if the PDF is in `data/docs/`.

| Key | Meaning |
|---|---|
| `apply_start`, `apply_end`, `exam_date` | `"YYYY-MM-DD"` |
| `dob_window` | `["YYYY-MM-DD", "YYYY-MM-DD"]` ("born not earlier than", "not later than") |
| `fee` | Rupees, as an integer (general category) |
| `null` | The PDF does not state it. If Vardi shows a value anyway, that counts as a wrong value. |
| Key left out | Not labelled; it is skipped. |

If a PDF has several entries with different values for a field (for example, flying and
ground duty DOB windows), label the value for the entry the notice is mainly about and
write that down in a `"note"` key.

`split` is `"dev"` or `"test"`. Put about a third of the PDFs in `dev` and look at
those while improving the extractor. Never tune on `test`. `vardi eval fields` reports
`test` by default (`--split dev` or `--split all` to change that).

## lists/: merit and result lists (target: 10–15 lists)

Each list needs a JSON file and a CSV file with the same name. Copy `_example.json.txt`
and `_example.csv.txt`.

- The CSV has the columns `roll` (required), `name` and `page`. Type every row on the
  pages you label.
- `pages` in the JSON says which pages you labelled, so a 40-page list can be
  checked on two or three pages. Leave it out only if you typed the whole list.
- `roll_pattern` is optional. It is a regex for that exam's roll numbers.

The report gives row precision and recall on roll numbers, an exact name match
(case and spacing ignored), and how often the "stated total = rows found" check passed.

## Projection backtest

The backtest needs no labels here. It uses the cited cycles in `config/entries.yaml`:
each cycle is predicted from the ones before it. An entry needs at least three official
cycles to be scored.
