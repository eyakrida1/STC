# Measure first, then improve (Arabic handwriting)

Based on the research report "Arabic handwriting OCR improvement" (December 2026). Its main
finding: **the most useful thing you can add is a small test set of your own form fields.**
Nobody has published an independent handwriting test of the Nuqta model, and no benchmark
covers Tunisian, mixed Arabic/French or dotted-line handwriting. So the app now helps you
measure, and every setting below is something you can test on your own data.
**None of this has been run with the real model yet.**

## What the app does now

| Change | Why (evidence) |
| --- | --- |
| The model gets the scan as it is, in grey (no black-and-white, no denoising) | Cleaning erases the dots that tell Arabic letters apart |
| Short answer limits per field kind (32 / 96 / 128 tokens, not hundreds) | Stops loops and invented continuations on small crops |
| Digit fields: Eastern digits become Western, a hint says "digits only", letters in a digit field are flagged; dates are tidied (5/3/2021 → 05/03/2021) | Mixed digit systems are a leading handwriting error |
| Blank fields never reach the model (ink detection, as before) | No made-up text on empty boxes |
| Flags: answer repeats itself, much longer or shorter than the writing, ran out of space, letters in a number | Cheap signals that catch loops and invention |
| Confidence from the model's token probabilities | A weak signal alone, useful together with the flags |
| Optional **second reader** (Nuqta 0.8B) flags fields where the two disagree | Agreement between two readers is a stronger signal than one |
| Review screen: red **check carefully** badge and a **Doubtful** filter | Look at risky fields first. Every field is still confirmed by a person |
| **"These scans may be used to improve the reader"** box at upload; nothing is exported for training without it | Child data law (see below) |
| Each correction keeps the machine's first guess next to the confirmed text | Shows where the reader is weak and is future training data |

Closed-list snapping (governorates and the like) was not added: these forms have no such
text field (sex and similar are tick boxes or code cells).

## Step 1: build the test set (about 100 fields per type)

1. Have several people fill blank copies with **invented** names, dates and numbers by hand
   (different people, different pens). Include blank and crossed-out fields.
2. Scan them. On the main page choose **I will type the values**, and **tick** the
   training box. Type the true values yourself (so no reader's guess is copied) and
   confirm each field.
3. `python3 tools/export_training_data.py` writes `dataset/` (crops, ink masks, manifest).

## Step 2: measure

```bash
bash tools/start_reader.sh                 # terminal 1
python3 tools/compare_readers.py "base=http://127.0.0.1:8080" tesseract=tesseract
```

You get, per field type: plain and folded character error, median, exact match, the share
that could skip review at 2 % errors ("auto"), the share flagged, and seconds per field.
Use `--set tune` to choose settings and `--set test` once, for the final number.

## Step 3: try one change at a time

```bash
python3 tools/compare_readers.py \
  "raw=http://127.0.0.1:8080" \
  "sharp=http://127.0.0.1:8080#prep=sharp" \
  "clean=http://127.0.0.1:8080#prep=clean" \
  "big=http://127.0.0.1:8080#upscale=1.5" \
  "digits=http://127.0.0.1:8080#grammar=1" \
  "two=http://127.0.0.1:8080#second=http://127.0.0.1:8081"
```

Other things to compare: the higher-precision file (`bash tools/start_reader.sh q8`, then
point the tool at it), a larger minimum image size for small crops
(`READER_IMAGE_MIN=256 bash tools/start_reader.sh`), and processor-only running
(`READER_NGL=0`), which is the safe start on a laptop with integrated graphics. Keep a
change only if it improves the **test** half by more than the noise: with 100 fields the
uncertainty is about ±6 to 8 points.

## Step 4: the second reader

```bash
bash tools/start_reader.sh small           # terminal 2, about 0.8 GB
OCR_VLM_URL2=http://127.0.0.1:8081 python3 app.py
```

Fields where the two readers differ by more than about a third of the letters are marked
"check carefully", with the second reading shown. The second reading is never merged into
the answer.

## Step 5: fine-tuning (when you have about 1,000 to 2,000 corrected crops)

The research found this is where the large gains are (models that fail on unfamiliar
handwriting commonly improve a lot when trained on matching data), but nobody has
published a Nuqta fine-tune, so the recipe is borrowed from similar Qwen-based models
(LoRA/QLoRA on a 4B model needs roughly an 8 GB graphics card). Train **on this machine**,
not on a foreign free GPU service: uploading child form crops abroad may count as a
transfer needing authorisation. Compare the tuned model with the untouched one on the held-aside test half.
Do not mix in public adult datasets without checking: they are research-licensed, and in
one study mixing adult data made child handwriting worse.

## Data protection

A secondary summary of Tunisian Organic Law 2004-63 says processing needs written consent
and a declaration to the data authority (INPDP); children's data also needs the guardian's
consent and the family judge's authorisation; transfers abroad need INPDP authorisation. The
law's text was not read directly and this is not legal advice. The safest training data is
**invented**: staff or consenting adults writing made-up names and dates on blank copies.
Ask a Tunisian data-protection adviser before using real forms.

## Not done, on purpose

* Text correction by a language model, dictionary "fixes" and adding Tesseract as a second
  reader: the research found they made handwriting results worse.
* Automatic acceptance of any field. Even at the end, flags only decide what a person looks
  at first.
