"""Make artificial "filled and scanned" pages from the blank forms.

They test geometry (which page, which field, which box). They use computer fonts,
so they say NOTHING about how well real handwriting is read.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.export import render_page                  # noqa: E402
from src.formmaps import FORMS                      # noqa: E402

ARABIC = ["أمين بن صالح", "سليانة", "شارع الحبيب بورقيبة", "السنة السادسة", "جيدة", "نجار", "فاطمة الزهراء",
          "يواظب على الحضور", "مركز الدفاع"]
LATIN = ["Amine Ben Salah", "Siliana", "Rue de la gare"]


def sample_value(field: dict, rng: random.Random):
    kind = field["type"]
    if field["kind"] == "code":
        return rng.choice(field["options"])["value"]
    if kind == "date":
        return f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(2008, 2026)}"
    if kind in {"cin", "phone"}:
        return "".join(rng.choice("0123456789") for _ in range(8))
    if kind == "mark":
        return "غ"
    if kind == "number" or field["kind"] == "comb":
        return str(rng.randint(1000, 99999999) if field["kind"] == "comb" else rng.randint(10, 99))
    return rng.choice(ARABIC + LATIN)


def fill_page(form_id: str, number: int, rng: random.Random, share: float = 0.5):
    """Return (clean filled page, {field key: value written})."""
    truth, fields = {}, []
    for field in FORMS[form_id]["pages"][number - 1].fields:
        entry = {"id": field["key"], "kind": field["kind"], "type": field["type"], "label": field["label"],
                 "reviewed": True, "value": ""}
        if field["kind"] == "checks":
            entry["options"] = [o["value"] for o in field["options"]]
            entry["quads"] = [o["quad"] for o in field["options"]]
        else:
            entry["quads"] = field["segments"]
            if field["kind"] == "code":
                entry["options"] = field["options"]
        if rng.random() < share:
            if field["kind"] == "checks":
                count = min(rng.randint(1, 2), len(field["options"])) if field["multi"] else 1
                entry["value"] = rng.sample(entry["options"], count)
            else:
                entry["value"] = sample_value(field, rng)
            truth[field["key"]] = entry["value"]
        fields.append(entry)
    image, _ = render_page({"form_id": form_id, "form_page": number, "fields": fields})
    return np.array(image.convert("L")), truth


def scan_effect(page: np.ndarray, rng: random.Random, turns: int | None = None) -> np.ndarray:
    """Tilt, shift, rescale, noise, JPEG and a quarter turn, like a rough scan."""
    height, width = page.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), rng.uniform(-1.5, 1.5), rng.uniform(0.97, 1.02))
    matrix[:, 2] += (rng.uniform(-25, 25), rng.uniform(-25, 25))
    out = cv2.warpAffine(page, matrix, (width, height), borderValue=255)
    noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, 6, out.shape)
    out = np.clip(out + noise, 0, 255).astype(np.uint8)
    ok, data = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 75])
    out = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    turns = rng.randrange(4) if turns is None else turns
    return np.rot90(out, turns).copy()
