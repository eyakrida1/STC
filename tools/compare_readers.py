"""Compare handwriting readers on fields your administrators have confirmed.

1. Scan filled forms, run the app with OCR_BACKEND=manual, type the true values.
   (Typing them yourself avoids favouring whichever reader suggested the text.)
2. python3 tools/export_training_data.py
3. Start the readers (tools/start_reader.sh, or tools/handwriting_server.py), then:

   python3 tools/compare_readers.py ai=http://127.0.0.1:8080 tesseract=tesseract \
                                    surya=http://127.0.0.1:8070/recognize

CER is the character error rate: 0 is perfect, lower is better. Only localhost or
private-network addresses are accepted, so no field image leaves your network.
"""

from __future__ import annotations

import json
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.engine import load_gray  # noqa: E402
from src.ocr_backends import HTTPBackend, LocalModelBackend, TesseractBackend  # noqa: E402

DATASET = ROOT / "dataset"


def normalise(text: str) -> str:
    """Ignore differences that are not reading errors (vowel marks, tatweel, spacing)."""
    text = unicodedata.normalize("NFKC", text).replace("ـ", "")
    text = "".join(c for c in text if unicodedata.category(c) not in {"Mn", "Cf"})
    return " ".join(text.split()).casefold()


def distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1]


def main(argv: list[str]) -> None:
    readers = dict(item.split("=", 1) for item in argv if "=" in item)
    manifest = DATASET / "manifest.jsonl"
    if not readers or not manifest.exists():
        sys.exit(__doc__)
    records = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line]
    records = [r for r in records if normalise(r["text"])]
    if not records:
        sys.exit("The manifest has no confirmed text yet.")
    print(f"{len(records)} confirmed fields")
    print(f"{'reader':<12}{'CER':>8}{'exact':>8}{'s/field':>9}{'failed':>8}")
    for name, url in readers.items():
        if url == "tesseract":
            backend = TesseractBackend()
        elif url.rstrip("/").endswith("/recognize"):
            backend = HTTPBackend(url)
        else:                                    # a llama.cpp server (tools/start_reader.sh)
            backend = LocalModelBackend(url)
        errors = characters = exact = failed = answered = 0
        started = time.time()
        for record in records:
            result = backend.recognize(load_gray(DATASET / record["image"]))
            if result.get("error"):
                failed += 1
                continue
            answered += 1
            truth, read = normalise(record["text"]), normalise(result["text"])
            errors += distance(truth, read)
            characters += len(truth)
            exact += truth == read
        if not answered:
            print(f"{name:<12}  no answers - is the server running?")
            continue
        print(f"{name:<12}{errors / characters:>8.3f}{exact / answered:>8.0%}"
              f"{(time.time() - started) / len(records):>9.2f}{failed:>8}")


if __name__ == "__main__":
    main(sys.argv[1:])
