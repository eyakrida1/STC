"""Local handwriting OCR HTTP server for the review app.

It binds only to 127.0.0.1 by default and accepts the JSON contract used by
src/ocr_backends.HTTPBackend: {"image": <base64 PNG>, "mask": <base64 PNG>,
"lang": "ara"} -> {"text": ..., "confidence": ...}.

Engines:
  HW_OCR_ENGINE=surya      local Surya OCR model (handwriting + Arabic support)
  HW_OCR_ENGINE=paddle     PaddleOCR line recognition (pip install paddleocr paddlepaddle).
                           HW_PADDLE_MODEL picks the model; the default reads Arabic.
                           Use latin_PP-OCRv5_mobile_rec for French-only trials.
                           Written from PaddleOCR's documented interface and NOT yet
                           run with the real model: check Arabic word order first.
  HW_OCR_ENGINE=tesseract  fallback for testing the endpoint contract

Start:
  python3 tools/handwriting_server.py
Then:
  OCR_BACKEND=http OCR_ENDPOINT=http://127.0.0.1:8070/recognize python3 app.py
"""

from __future__ import annotations

import base64
import io
import os
import re
import statistics

from flask import Flask, jsonify, request
from PIL import Image

app = Flask(__name__)
ENGINE = os.environ.get("HW_OCR_ENGINE", "auto").lower()
PREFER_MASK = os.environ.get("HW_OCR_PREFER_MASK", "1") == "1"
HOST = os.environ.get("HW_OCR_HOST", "127.0.0.1")
PORT = int(os.environ.get("HW_OCR_PORT", "8070"))

PADDLE_MODEL = os.environ.get("HW_PADDLE_MODEL", "arabic_PP-OCRv5_mobile_rec")

_predictor = None
_paddle = None
_engine_used = None


def _load_surya():
    global _predictor
    if _predictor is None:
        from surya.inference import SuryaInferenceManager
        from surya.recognition import RecognitionPredictor
        _predictor = RecognitionPredictor(SuryaInferenceManager())
    return _predictor


def _clean_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def _read_surya(image: Image.Image) -> tuple[str, float]:
    predictor = _load_surya()
    predictions = predictor([image])
    result = predictions[0]
    texts: list[str] = []
    confidences: list[float] = []
    blocks = getattr(result, "blocks", None)
    if blocks:
        for block in blocks:
            text = getattr(block, "html", None) or getattr(block, "text", None)
            text = _clean_html(text)
            if text:
                texts.append(text)
                confidences.append(float(getattr(block, "confidence", 0.5) or 0.5))
    else:                                    # Surya v1 schema
        for line in getattr(result, "text_lines", []) or []:
            text = (getattr(line, "text", "") or "").strip()
            if text:
                texts.append(text)
                confidences.append(float(getattr(line, "confidence", 0.5) or 0.5))
    return " ".join(texts), (statistics.mean(confidences) if confidences else 0.0)


def _read_paddle(image: Image.Image) -> tuple[str, float]:
    global _paddle
    import numpy as np
    if _paddle is None:
        from paddleocr import TextRecognition
        _paddle = TextRecognition(model_name=PADDLE_MODEL)
    result = next(iter(_paddle.predict(np.array(image.convert("RGB")), batch_size=1)))
    return str(result["rec_text"]).strip(), float(result["rec_score"])


def _read_tesseract(image: Image.Image, lang: str) -> tuple[str, float]:
    import subprocess
    languages = {"ara": "ara", "fra": "fra", "fr": "fra", "eng": "eng"}.get(
        lang, "ara+fra+eng")
    process = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", languages, "--psm", "7", "tsv"],
        input=_png_bytes(image), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        check=False, timeout=25)
    words, confidences = [], []
    for row in process.stdout.decode("utf-8", "replace").splitlines()[1:]:
        parts = row.split("\t")
        if len(parts) < 12 or not parts[11].strip():
            continue
        try:
            confidence = float(parts[10])
        except ValueError:
            continue
        if confidence > 0:
            words.append(parts[11].strip())
            confidences.append(confidence)
    return " ".join(words), (statistics.mean(confidences) / 100.0 if confidences else 0.0)


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _decode(value: str | None) -> Image.Image | None:
    if not value:
        return None
    return Image.open(io.BytesIO(base64.b64decode(value))).convert("L")


@app.route("/recognize", methods=["POST"])
def recognize():
    global _engine_used
    data = request.get_json(force=True)
    lang = data.get("lang", "ara")
    image = _decode(data.get("image"))
    mask = _decode(data.get("mask"))
    if image is None and mask is None:
        return jsonify({"error": "no image"}), 400
    chosen = mask if (PREFER_MASK and mask is not None) else image

    engine = ENGINE
    if engine == "auto":
        try:
            _load_surya()
            engine = "surya"
        except Exception:
            engine = "tesseract"
    try:
        if engine == "surya":
            text, confidence = _read_surya(chosen)
        elif engine == "paddle":
            text, confidence = _read_paddle(chosen)
        elif engine == "tesseract":
            text, confidence = _read_tesseract(chosen, lang)
        else:
            raise ValueError(f"unknown HW_OCR_ENGINE: {engine}")
    except Exception as exc:
        return jsonify({"error": str(exc), "engine": engine}), 500
    _engine_used = engine
    return jsonify({"text": text, "confidence": round(confidence, 3),
                    "engine": engine})


@app.route("/health")
def health():
    return jsonify({"ok": True, "engine_setting": ENGINE,
                    "loaded_engine": _engine_used})


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
