# Handwriting reader that autofills digital forms

Scan a paper form from a Tunisian child-care centre (Arabic and French). A local AI model reads the
writing, a person confirms every value, and the digital form is filled in. Everything runs on your own
computer: no scan is sent to a cloud service.

**Overview PDF:** [docs/Handwriting_reader_overview.pdf](docs/Handwriting_reader_overview.pdf)

| 19 | 100% local | 4 | 51 |
| --- | --- | --- | --- |
| forms mapped, 72 pages | nothing leaves the PC | outputs: PDF, Word, JSON, SQLite | automated tests |

> **Status:** the full chain works end to end and is tested with a stand-in reader. Form recognition is
> measured on artificial scans (216 of 216 pages found). **Handwriting accuracy on real forms is not
> measured yet**: the first thing to do is build a test set (see [Things to improve](#things-to-improve)).

## How it works

1. **Scan.** PDF or image, any number of pages, rotation allowed.
2. **Recognise.** Finds which form and page it is, and where each field sits.
3. **Read.** Cuts out each written field and transcribes it with the local AI reader.
4. **Review.** The value sits next to the scan. Risky fields are flagged. A person confirms.
5. **Autofill.** Confirmed values go into the digital form and the exports.

## What it includes

- **Form recognition.** Matches a scan to one of 72 mapped pages (ORB features and a homography) and
  straightens rotated or bent pages.
- **Field and tick detection.** Finds written fields and ticked boxes by comparing with the blank form.
  Empty fields are skipped.
- **Local AI handwriting reader.** Nuqta-Arabic-OCR 4B served by llama.cpp on the same computer. Arabic
  first, French supported.
- **Safeguards on every answer.** Output length limits per field type, digit rules (Eastern digits
  converted, letters flagged, dates checked), loop detection and a confidence score. Risky fields are
  marked "check carefully".
- **Review screen.** Scan crop beside the value, a filter for doubtful fields, nothing exported until
  confirmed.
- **Autofilled outputs.** Filled PDF, Word table, JSON and a SQLite database.
- **Second reader (optional).** Nuqta 0.8B reads the same crop; disagreements are flagged.
- **Fallback readers (optional).** Tesseract for printed text; Surya or PaddleOCR through a small local
  server.
- **Consent-gated data collection.** Corrected fields can be exported as a dataset, only for scans marked
  as usable.
- **Measuring tool.** Scores any reader on confirmed fields: error rate per field type, exact match, speed.

## Autofilled digital forms

The 19 blank forms are the templates. After review, confirmed values are written into them.

![Form 08, page 1, filled from confirmed values (invented demo data)](docs/images/filled_form_example.png)

*Form 08, page 1, filled from confirmed values. Invented demo data, not a real child.*

| Output | What you get |
| --- | --- |
| Filled PDF | The form pages with confirmed values in place, at 300 dpi, in form order |
| Word (.docx) | One right-to-left table per page, grouped by section: label and value |
| JSON | Every field with value, status, warnings and source (machine or administrator) |
| SQLite | The records and the event log |

Ticked options get a cross on the matching box. Only confirmed values are written. Text too long for its
field goes on an annex page, so nothing is silently cut.

**Good to know:** the PDF is the form's page with the text drawn onto it. It is not an editable, fillable
PDF (see the improvements below).

## Quick start

```bash
pip install -r requirements.txt
python app.py                      # then open http://localhost:8000  (PORT=8010 python app.py for another port)
```

Python 3.10 or newer. Try it with the pages in `samples/` (select all pages of one form).

**AI reader (recommended for handwriting)**

```bash
sudo pacman -S llama-cpp           # Arch / CachyOS. Other systems: https://github.com/ggml-org/llama.cpp
bash tools/start_reader.sh         # terminal 1: first start downloads about 3.6 GB. Leave it open.
python app.py                      # terminal 2
```

Modes: `bash tools/start_reader.sh` (main, 4B), `q8` (higher precision), `small` (0.8B second reader on
port 8081; then start the app with `OCR_VLM_URL2=http://127.0.0.1:8081`). Without the AI reader the app
falls back to Tesseract (printed text only: `tesseract-ocr tesseract-ocr-ara tesseract-ocr-fra`) or to
typing values by hand.

## What it uses

| Layer | Technology | Used for |
| --- | --- | --- |
| Application | Python 3.10+, Flask | Upload page, review screen, exports, local API |
| Image processing | OpenCV, NumPy, Pillow | Form matching, straightening, ink detection, field crops |
| Documents | PyMuPDF, python-docx, arabic-reshaper, python-bidi | PDF in and out, Word export, correct right-to-left Arabic |
| Storage | SQLite, JSON files | Records, event log, job results |
| AI reader | llama.cpp `llama-server`, Nuqta-Arabic-OCR 4B (Q4_K_M, about 3.6 GB) | Handwriting transcription over a local OpenAI-style API on 127.0.0.1 |
| Second reader | Nuqta-Arabic-OCR 0.8B (Q4_K_M, about 0.8 GB) | Optional cross-check |
| Other readers | Tesseract; Surya or PaddleOCR via an HTTP wrapper | Printed-text fallback; optional alternatives |
| Front end | HTML and JavaScript | Upload and review screens, no framework |
| Quality | pytest, Playwright, a fake llama-server | 51 tests and a browser check without downloading a model |

## Tools

| Tool | What it does |
| --- | --- |
| `app.py` | The web app: upload, review, export |
| `tools/start_reader.sh` | Starts the local AI reader (main, q8, small) |
| `tools/compare_readers.py` | Scores readers on confirmed fields and compares settings in one run |
| `tools/export_training_data.py` | Exports crops, masks and confirmed text, only for scans marked as usable |
| `tools/handwriting_server.py` | Wraps Surya, PaddleOCR or Tesseract behind the same interface |
| `tools/evaluate.py` | Measures recognition and field detection on artificial scans |
| `tools/show_fields.py` | Draws the field maps on the blank pages |
| `tools/make_demo.py` | Recreates the sample scans |

## Measurements (artificial scans)

`python tools/evaluate.py` fills the blank pages with computer fonts, tilts, shifts, adds noise and turns
them, then processes them. Last full run (3 rounds, 216 pages):

- form and page recognised: **216 / 216** (6 of them table-only pages placed by page order)
- filled fields detected: **2345 / 2371** (98.9 %); misses were mostly short symbols in the competency
  table of form 11 and a few small boxes in forms 09 and 18
- empty fields wrongly reported as filled: **0 / 3128**
- about 5-6 seconds per page on 2 processor cores, without a handwriting reader

Field positions of forms 18-22 come from the PDF files themselves. Print and scan them at **100 % size**
and check one real printout of each. **Real paper will be worse:** on a bent, speckled blank scan 4 of 135
fields were wrongly reported as written. Handwriting accuracy has not been measured.

## Things to improve

In order of value. The first two decide whether the rest is worth doing.

| # | Item | When |
| --- | --- | --- |
| 1 | **Measure on real handwriting.** Build a test set of about 100 invented-data fields per type from several writers and score it with `compare_readers.py`. Today there is no accuracy number. | Now |
| 2 | **Tune the reader on that test set.** Compare image modes (raw, sharp, clean), upscaling, the digit grammar, the higher-precision model and the second reader. Keep what wins on the held-out half. | Now |
| 3 | **Truly editable digital forms.** Replace text drawn on a page image with a fillable PDF, or a Word layout mirroring each form. | Next |
| 4 | **Fine-tune on corrections.** At about 1,000 to 2,000 confirmed crops, fine-tune the model on this machine and compare with the untouched one. | Next |
| 5 | **Smarter review.** Calibrate flag thresholds on real data, fast-track fields that are reliably right, keyboard shortcuts. | Next |
| 6 | **French and mixed text.** The model is Arabic-focused; test French and mixed fields and add a prompt or reader if they lag. | Later |
| 7 | **Speed and deployment.** Seconds per field on the target laptop, batching, a service with logins and roles. | Later |
| 8 | **Data protection sign-off** before using real children's forms for training (Law 2004-63: consent, guardian and judge authorisation, INPDP). Invented data is the safe option until then. | Later |

How to build the test set and measure: [docs/MEASURE_AND_IMPROVE.md](docs/MEASURE_AND_IMPROVE.md).
Reader options: [docs/READERS.md](docs/READERS.md).

## Safety

- Listens on `127.0.0.1` only. For network use set `HOST`, `APP_AUTH=1`, `APP_USER`, `APP_PASSWORD`
  (8+ characters) and `APP_SECRET`, and put HTTPS in front of it.
- Requests from other web sites are refused; job paths are strictly checked.
- Reader addresses must be `localhost` or a private IP address.
- **Not yet done:** encryption of stored scans and the database, per-user accounts, retention rules, a
  production web server. Scans stay in `out/` until the job is deleted; confirmed entries and the event log
  are in `out/audit.sqlite`.
- These are children's social and psychological records. Check the legal requirements (INPDP in Tunisia)
  before using real ones.

## Layout

```
app.py                      web app
src/formmaps.py             fields of forms 03-17 (edit labels here)
src/formmaps_psych.py       fields of forms 18-22
src/engine.py               page recognition, alignment, ink detection
src/pipeline.py             files -> reviewable job
src/ocr_backends.py         AI reader / Tesseract / handwriting server / manual
src/reading.py              text helpers shared by the reader and the measuring tool
src/export.py               filled PDF, Word, JSON
src/validate.py             date, ID, phone and number checks
src/audit.py                SQLite records and event log
blank_forms/                upright blank pages (long side 3508 pixels)
tools/                      reader, measuring and export tools (see above)
docs/                       guides, overview PDF
tests/                      python -m pytest -q   (pip install pytest)
out/                        jobs (created when the app runs; contains personal data)
```

## Changing or adding a form

1. Save each blank page upright, 2480x3508 (or 3508x2480), greyscale, as `blank_forms/f<form>_<page>.png`.
2. Add the form in `src/formmaps.py`. Coordinates are half the image pixels.
3. Run `python tools/show_fields.py` and look at `out/field_overlays/`.
4. Run the tests and `python tools/evaluate.py`.

Forms **not** mapped: 01 and 02 (a procedure guide and a flowchart) and 23 (an already completed list). The
table-only second page of forms 20 and 21 has no printed text: upload it right after page 1, or choose the
form.
