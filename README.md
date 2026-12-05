# Scanned-form digitization (Arabic / French)

An administrator scans a paper form. The app recognises which form and page it is, finds
what was written or ticked, shows each field beside the scan, and writes the **confirmed**
values into a clean copy of the form (PDF), a Word file and JSON. It runs on your own
computer.

## Start

```bash
pip install -r requirements.txt
python app.py                     # then open http://localhost:8000
```

Python 3.10 or newer. Try it with the pages in `samples/` (select all pages of one form).

Optional text reader: Tesseract with Arabic and French
(`sudo apt-get install tesseract-ocr tesseract-ocr-ara tesseract-ocr-fra`; on Windows use
an installer that includes those languages and add it to PATH). Without it, values are
typed by the administrator. For handwriting see `docs/HANDWRITING.md` and `docs/STEPS.md`.

## What works, and how well

| Part | Status |
| --- | --- |
| Mapped forms | 19 forms, 72 pages: 03, 04, 05, 06, 08, 09, 10, 11 (also reads 07), 12-22 |
| **Not** mapped | 01, 02 (a procedure guide and a flowchart: nothing to fill), 23 (an already completed list, not a blank form) |
| Table-only second page of 20 and 21 | No printed text: upload it right after page 1, or choose the form |
| Recognising form and page; rotated pages; several files at once | Measured on artificial scans, see below |
| Finding written fields and ticked boxes | Measured on artificial scans, see below |
| Reading handwriting | **Not solved and not measured.** Measure it with your own forms first: `docs/MEASURE_AND_IMPROVE.md`. Start the AI reader (`bash tools/start_reader.sh`, see `docs/READERS.md`). Without it, Tesseract is used, which reads printed text only |
| AI reader (llama.cpp with Nuqta Arabic OCR) | Connected and tested with a stand-in; not yet run with the real model |
| Local handwriting server (Surya or PaddleOCR) | Connections provided; never run with the real models. See `docs/READERS.md` |
| Review screen, confirmed-only PDF / Word, JSON, SQLite, event log | Covered by tests |

### Measurements (artificial scans)

`python tools/evaluate.py` fills the blank pages with computer fonts, tilts, shifts, adds
noise and turns them, then processes them. On the last full run (3 rounds, 216 pages):

- form and page recognised: 216 / 216 (6 of them table-only pages placed by page order)
- filled fields detected: 2345 / 2371 (98.9 %). Misses were mostly short symbols in the
  competency table of form 11, plus a few small boxes in forms 09 and 18
- empty fields wrongly reported as filled: 0 / 3128
- processing time: about 5-6 seconds per page on 2 processor cores, without a handwriting reader

Field positions of forms 18-22 come from the PDF files themselves. Print and scan them at
**100 % size** and check one real printout of each.

**Real paper will be worse.** On a bent, speckled *blank* scan (the second copy of form 07)
4 of 135 fields were wrongly reported as written. No filled real forms were available.

## Safety

- Listens on `127.0.0.1` only. For network use set `HOST`, `APP_AUTH=1`, `APP_USER`,
  `APP_PASSWORD` (8+ characters) and `APP_SECRET`, and put HTTPS in front of it.
- Requests from other web sites are refused; job paths are strictly checked.
- The handwriting server address must be `localhost` or a private IP address.
- **Not yet done:** encryption of stored scans and the database, per-user accounts,
  retention rules, a production web server. Scans stay in `out/` until the job is deleted;
  confirmed entries and the event log are in `out/audit.sqlite`.
- These are children's social and psychological records. Check the legal requirements
  (INPDP in Tunisia) before using real ones.

## Layout

```
app.py                      web app
src/formmaps.py             fields of forms 03-17 (edit labels here)
src/formmaps_psych.py       fields of forms 18-22
src/engine.py               page recognition, alignment, ink detection
src/pipeline.py             files -> reviewable job
src/export.py               filled PDF, Word, JSON
src/ocr_backends.py         AI reader / Tesseract / handwriting server / manual
src/validate.py             date, ID, phone and number checks
src/audit.py                SQLite records and event log
blank_forms/                upright blank pages (long side 3508 pixels)
tools/show_fields.py        draw the field maps on the blank pages
tools/evaluate.py           measure recognition and detection
tools/make_demo.py          recreate the sample scans
tools/start_reader.sh       starts the AI reader
tools/handwriting_server.py endpoint for Surya or PaddleOCR
tools/compare_readers.py    score readers on confirmed fields
tools/export_training_data.py
tests/                      python -m pytest -q   (pip install pytest)
out/                        jobs (created when the app runs; contains personal data)
```

## Changing or adding a form

1. Save each blank page upright, 2480x3508 (or 3508x2480), greyscale, as
   `blank_forms/f<form>_<page>.png`.
2. Add the form in `src/formmaps.py`. Coordinates are half the image pixels.
3. Run `python tools/show_fields.py` and look at `out/field_overlays/`.
4. Run the tests and `python tools/evaluate.py`.
