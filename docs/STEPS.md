# Step-by-step: from a paper form to a filled digital document

Use this on your **PC with the NVIDIA GPU**. The same steps work on CPU, just slower.

---

## STEP 1 — Get the project onto your PC

1. Download the latest project zip (or clone your branch).
2. Unzip it to a simple path, e.g. `C:\ocr\ocr_digitalization` (Windows) or
   `~/ocr_digitalization` (Linux).
3. Open a terminal in that folder.

Check you have Python 3.11 or newer:

```bash
python3 --version      # Linux/macOS
python --version       # Windows
```

---

## STEP 2 — Create an isolated Python environment

**Linux/macOS**

```bash
cd ~/ocr_digitalization
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

**Windows PowerShell**

```powershell
cd C:\ocr\ocr_digitalization
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

If PowerShell blocks activation, run
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.

---

## STEP 3 — Install the basic dependencies

```bash
pip install -r requirements.txt
```

This installs PyMuPDF, OpenCV, Pillow, Flask, python-docx and the Arabic text-shaping
libraries. No document data is uploaded by any of these packages.

---

## STEP 4 — Check your GPU

```bash
nvidia-smi
```

You should see your NVIDIA card, its VRAM, and a CUDA version at the top right.
If the command is missing, install the driver first — the model will not use the GPU.

---

## STEP 5 — Install CUDA PyTorch

Go to https://pytorch.org/get-started/locally/ and copy the command matching **your**
CUDA version from `nvidia-smi`. Example for CUDA 12.1:

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
```

Verify:

```bash
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Expected: `True` and your GPU name. If `False`, stop and fix CUDA/PyTorch before step 6.

---

## STEP 6 — Install the handwriting OCR model

```bash
pip install surya-ocr flask pillow
```

Surya runs its model in a separate server. With an NVIDIA GPU it starts a vLLM container,
so install Docker (or Podman) with NVIDIA GPU support. Without a GPU, install llama.cpp so
that the `llama-server` command is available. The first reading downloads the model
(large, one-time). These steps have not been tried with the real model: see the
[Surya instructions](https://github.com/datalab-to/surya) and `docs/READERS.md`.

---

## STEP 7 — Start the local handwriting service

**Linux/macOS**

```bash
HW_OCR_ENGINE=surya python3 tools/handwriting_server.py
```

**Windows PowerShell**

```powershell
$env:HW_OCR_ENGINE="surya"
python tools\handwriting_server.py
```

It should say it is running on `http://127.0.0.1:8070`. Check in a second terminal:

```bash
curl http://127.0.0.1:8070/health
```

Expected JSON: `{"ok":true,"engine":"surya",...}`. Leave this terminal open.

---

## STEP 8 — Start the review app (no login)

There is **no login** by default. In a **second** terminal, in the same folder:

**Linux/macOS**

```bash
export OCR_BACKEND=http
export OCR_ENDPOINT=http://127.0.0.1:8070/recognize
python3 app.py
```

**Windows PowerShell**

```powershell
$env:OCR_BACKEND="http"
$env:OCR_ENDPOINT="http://127.0.0.1:8070/recognize"
python app.py
```

Open **http://localhost:8000** in your browser — it goes straight to the dashboard.
If you later need a login, add `APP_AUTH=1`, `APP_USER`, `APP_PASSWORD` and `APP_SECRET`.

---

## STEP 9 — Process your first real scan

1. Click **Choose files** and select a PDF, or all the page images of a form.
   - Scan at **300 dpi**, flat, with the whole page in frame.
2. Leave **Form → Detect automatically**. If a page is reported as unknown, choose the form.
3. Leave **Text reader → Automatic** (your handwriting server if `OCR_BACKEND=http` is set).
4. Click **Start**. Allow several seconds per page.

---

## STEP 10 — Review and correct

1. The left side shows the aligned scan. Orange regions still need checking; green are confirmed.
2. The right side shows each field's cut-out from the scan beside its value.
3. Correct the value, then press **Confirm**. "type it in" means nothing was read.
4. **All fields** lists everything on the page, for anything the ink check missed.
5. Check the cut-outs and tick boxes carefully: a mark can be missed or wrongly found.

---

## STEP 11 — Export the filled document

- **Filled PDF** — the blank form with confirmed values written in.
- **Word** — labels and confirmed values.
- **JSON** — every field, with its confirmation status.

The dashboard also offers the SQLite records and event log.

---

## STEP 12 — Collect training data

```bash
python tools/export_training_data.py
```

This creates `dataset/manifest.jsonl` and `dataset/images/` from confirmed single-line
fields. Keep that folder private: it contains real names and case data.

---

## Quick troubleshooting

| Symptom | Fix |
| --- | --- |
| The app refuses to start | Network access or login needs `APP_AUTH=1` and an `APP_PASSWORD` of 8+ characters. |
| "403 Forbidden" | Open the app as `http://localhost:8000`, or enable the login for network use. |
| `torch.cuda.is_available()` is `False` | Reinstall PyTorch with the matching CUDA command; check `nvidia-smi`. |
| `/health` shows `tesseract` after a reading | Surya import failed; check the server terminal and reinstall `surya-ocr`. |
| Page "matches no known form" | Rescan flat and complete, or choose the form. Forms 01, 02 and 23 are not mapped. Page 2 of forms 20 and 21 must follow page 1, or choose the form. |
| Many empty fields shown as written | The scan is bent, dirty or dark. Rescan; leave wrong ones unconfirmed. |

---

## What to send me next

1. Three to five **filled scans of the same blank forms**, with children's names and
   identifying details blacked out — this is the only way to measure real accuracy.
2. If something fails, paste the terminal error from either the handwriting service or
   the review app, plus the output of `nvidia-smi`.
3. Tell me which form numbers you scan most often, so I can prioritise their field labels.
