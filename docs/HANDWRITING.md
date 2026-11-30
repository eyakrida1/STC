# Improving handwriting recognition in this repo

## Why the current reader struggles

**Use the AI reader first:** `bash tools/start_reader.sh`, explained in `docs/READERS.md`. The
rest of this page covers other options.

Without it the app uses Tesseract (Arabic, then French if unsure; digits with English), which is
built for **printed** text.
The form crops are small (18–40 px high), the scans are faint and speckled, the writing
crosses dotted rules, and Arabic is right-to-left with connected glyphs. Those four
things together explain the garbled output you see in review. The field detection and
autofill geometry are fine; the weak link is only the text recognizer.

## Ranked improvement paths

### 1. Plug in a local handwriting model (biggest immediate gain)

Surya and PaddleOCR can both run on your own machine. How they compare, licences, and how
to measure them on your own forms are in `docs/READERS.md`.

```bash
pip install surya-ocr            # needs Docker or llama.cpp too: see STEPS.md step 6
cd ocr_digitalization
python3 tools/handwriting_server.py          # binds 127.0.0.1:8070
# in a second terminal:
OCR_BACKEND=http OCR_ENDPOINT=http://127.0.0.1:8070/recognize python3 app.py
```

`tools/handwriting_server.py` receives both the grey field crop and a black-and-white
ink mask. It uses the grey crop; set `HW_OCR_PREFER_MASK=1` to try the mask. It reads Surya's `blocks`
output. No scan is sent off the machine.

If Surya is not installed, the same server falls back to Tesseract, so the endpoint
contract can be tested before downloading a large model.

#### On your PC with an NVIDIA GPU (chosen runtime)

```bash
# 1. Check driver: nvidia-smi must show your card and a CUDA version
# 2. Install a CUDA-enabled PyTorch build (pick the command matching your CUDA):
#    https://pytorch.org/get-started/locally/
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121

# 3. Install Surya and the local server dependencies
pip install surya-ocr flask pillow

# 4. Start the handwriting service (listens only on this PC)
HW_OCR_ENGINE=surya python3 tools/handwriting_server.py
# Windows PowerShell:
#   $env:HW_OCR_ENGINE="surya"; python3 tools\handwriting_server.py

# 5. Point the review app at it
OCR_BACKEND=http OCR_ENDPOINT=http://127.0.0.1:8070/recognize python3 app.py
```

Surya also needs Docker or Podman for its vLLM server (llama.cpp without a GPU); see
step 6 of `docs/STEPS.md`. The first run downloads model weights and is slow. Keep the
service bound to `127.0.0.1` so no child record leaves the PC.

For real handwriting test images, see `docs/HANDWRITING_DATASETS.md`.

### 2. Build a small dataset from administrator corrections

Every confirmed value is saved to `out/<job>/result.json`. Turn the confirmed
single-line fields into a training manifest:

```bash
python3 tools/export_training_data.py
# -> dataset/manifest.jsonl, dataset/images/*.png
```

Start with 200-500 confirmed fields. That is enough for an error analysis; fine-tuning a
recognition model on *your* forms and vocabulary may need considerably more.

### 3. Add field-level priors

`src/formmaps.py` gives each field a type (date, cin, phone, number) and
`src/validate.py` checks values against it. Possible next step: a lexicon of the names
and places used at your centre. Tick boxes are never sent to OCR.

### 4. Improve the scan itself

- Ask administrators to scan flat, at 300 dpi, without cutting the edges (form 04 is
  cut off in the source folder).
- Detection thresholds are at the top of `src/engine.py` (`INK_LEVEL`, `MARK_LEVEL`,
  `MIN_AREA`). After changing them, run `python3 tools/evaluate.py`.

## What is realistic to expect

- No handwriting accuracy has been measured for this project: there are no filled copies
  of the mapped forms to measure it on.
- Tesseract reads printed text; do not rely on it for handwriting, including digits.
- A handwriting model (Surya or one fine-tuned on your data) is expected to do better on
  Arabic cursive, but measure it on real filled forms before relying on it.
- Keep the administrator confirmation step and treat every reading as a draft.

## Privacy reminder

Surya weights are downloaded once; inference then runs locally. Keep
`OCR_ENDPOINT` pointed at `127.0.0.1` or a private IP — `HTTPBackend` rejects public
URLs. The dataset you build contains personal data; store it with the same controls as
the original files and check INPDP requirements before any model training.
