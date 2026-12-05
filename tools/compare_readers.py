"""Measure handwriting readers on fields your administrators have confirmed.

1. Scan filled forms (invented data or written consent), tick "These scans may be
   used to improve the reader", run the app with the reader "I will type the
   values" and type the true values yourself, so no reader's guess is copied.
2. python3 tools/export_training_data.py
3. Start the readers (tools/start_reader.sh), then, for example:

   python3 tools/compare_readers.py ai=http://127.0.0.1:8080 tesseract=tesseract
   python3 tools/compare_readers.py "raw=http://127.0.0.1:8080" \\
        "sharp=http://127.0.0.1:8080#prep=sharp" \\
        "two=http://127.0.0.1:8080#second=http://127.0.0.1:8081"

   A reader is: tesseract | http://host:port (llama.cpp reader) | http://host:port/recognize
   (handwriting_server.py). Options after # (separated by ;) for llama.cpp readers:
   prep=raw|sharp|clean  upscale=1.5  grammar=1  second=URL  prompt=TEXT

Options:  --set tune|test   use half of the writers (a job is one writer's scan) for
                            choosing settings, the other half only for the final number
          --limit N         read only the first N fields (a quick trial)

Numbers: CER is the share of characters that are wrong (0 = perfect). "plain" counts
every difference; "folded" ignores vowel marks and hamza/dot-form variants that a
reviewer reads past (أ/ا, ى/ي, ة/ه). Exact is the share of fields that are right
after folding; it matters more for forms, because one wrong letter in a short
field is a large CER. "median" is shown next to the mean because one looping answer
can distort the mean. "auto" is the share of fields that could skip review while
staying at or under 2% wrong, using the reader's own flags and confidence; the
per-type table shows where the reader is weak. Only localhost or private-network
addresses are accepted, so no field image leaves your network.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.engine import load_gray  # noqa: E402
from src.ocr_backends import HTTPBackend, LocalModelBackend, TesseractBackend  # noqa: E402
from src.reading import distance, fold_arabic, plain  # noqa: E402

DATASET = ROOT / "dataset"
NUMERIC = {"date", "number", "cin", "phone"}
AUTO_ERROR = 0.02


def build_reader(spec: str):
    url, _, options = spec.partition("#")
    if url == "tesseract":
        return TesseractBackend()
    if url.rstrip("/").endswith("/recognize"):
        return HTTPBackend(url)
    settings = dict(item.split("=", 1) for item in options.split(";") if "=" in item)
    backend = LocalModelBackend(
        url, prep=settings.get("prep"),
        upscale=float(settings["upscale"]) if "upscale" in settings else None,
        grammar=settings.get("grammar") == "1" if "grammar" in settings else None,
        second=settings.get("second"))
    if backend.status() != "ready":
        sys.exit(f"The reader at {url} is not ready (not running or still loading).")
    if "prompt" in settings:
        backend.prompt = settings["prompt"]
    return backend


def writer_half(job_id: str) -> str:
    return "tune" if int(hashlib.sha1(job_id.encode()).hexdigest(), 16) % 2 == 0 else "test"


def load_records(which: str | None, limit: int | None) -> list[dict]:
    manifest = DATASET / "manifest.jsonl"
    if not manifest.exists():
        sys.exit(__doc__)
    records = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line]
    records = [r for r in records if fold_arabic(r["text"])]
    if which:
        records = [r for r in records if writer_half(r["job_id"]) == which]
    return records[:limit] if limit else records


def score(rows: list[dict]) -> dict:
    """rows: one dict per answered field with truth, read, flagged, confidence."""
    plain_errors = folded_errors = plain_chars = folded_chars = 0
    folded_cer, exact = [], 0
    for row in rows:
        a, b = plain(row["truth"]), plain(row["read"])
        fa, fb = fold_arabic(row["truth"]), fold_arabic(row["read"])
        plain_errors += distance(a, b)
        plain_chars += len(a)
        d = distance(fa, fb)
        folded_errors += d
        folded_chars += len(fa)
        folded_cer.append(d / max(1, len(fa)))
        exact += fa == fb
        row["wrong"] = fa != fb
    ranked = sorted(rows, key=lambda r: (r["flagged"], -r["confidence"]))
    auto = wrong = 0
    for index, row in enumerate(ranked, 1):
        wrong += row["wrong"]
        if row["flagged"]:
            break
        if wrong / index <= AUTO_ERROR:
            auto = index
    return {"n": len(rows), "plain": plain_errors / max(1, plain_chars),
            "folded": folded_errors / max(1, folded_chars),
            "median": statistics.median(folded_cer) if folded_cer else 0.0,
            "exact": exact / max(1, len(rows)), "auto": auto / max(1, len(rows)),
            "flagged": sum(r["flagged"] for r in rows) / max(1, len(rows))}


def main(argv: list[str]) -> None:
    which = limit = None
    readers = {}
    arguments = iter(argv)
    for item in arguments:
        if item == "--set":
            which = next(arguments, None)
            if which not in {"tune", "test"}:
                sys.exit("--set must be tune or test")
        elif item == "--limit":
            limit = int(next(arguments, "0")) or None
        elif "=" in item:
            name, spec = item.split("=", 1)
            readers[name] = spec
    if not readers:
        sys.exit(__doc__)
    records = load_records(which, limit)
    if not records:
        sys.exit("No confirmed fields to test with yet. Follow the steps at the top of this file.")
    writers = len({r["job_id"] for r in records})
    print(f"{len(records)} confirmed fields from {writers} scan(s)"
          + (f" ({which} half)" if which else ""))
    if writers < 6:
        print("Note: few writers. Results from fewer than about 6 different writers say little.")
    header = f"{'reader':<10}{'type':<9}{'n':>5}{'plain':>8}{'folded':>8}{'median':>8}{'exact':>7}{'auto':>7}{'flag':>7}"
    for name, spec in readers.items():
        backend = build_reader(spec)
        rows, failed = [], 0
        started = time.time()
        for record in records:
            image = load_gray(DATASET / record["image"])
            mask = load_gray(DATASET / record["mask"]) if record.get("mask") else None
            lang = "num" if record.get("type") in NUMERIC else "ara"
            result = backend.recognize(image, lang, "", mask, record.get("kind", "line"))
            if result.get("error"):
                failed += 1
                continue
            rows.append({"type": record.get("type", "text"), "truth": record["text"],
                         "read": result["text"], "confidence": float(result.get("confidence", 0)),
                         "flagged": bool(result.get("warning")) or not result["text"]})
        if not rows:
            print(f"{name}: no answers - is the server running?")
            continue
        seconds = (time.time() - started) / len(records)
        print(f"\n{header}")
        total = score(rows)
        print(f"{name:<10}{'all':<9}{total['n']:>5}{total['plain']:>8.3f}{total['folded']:>8.3f}"
              f"{total['median']:>8.3f}{total['exact']:>7.0%}{total['auto']:>7.0%}{total['flagged']:>7.0%}")
        by_type = defaultdict(list)
        for row in rows:
            by_type[row["type"]].append(row)
        for kind, group in sorted(by_type.items()):
            part = score(group)
            print(f"{'':<10}{kind:<9}{part['n']:>5}{part['plain']:>8.3f}{part['folded']:>8.3f}"
                  f"{part['median']:>8.3f}{part['exact']:>7.0%}{part['auto']:>7.0%}{part['flagged']:>7.0%}")
        print(f"{'':<10}{seconds:.2f} s per field, {failed} failed")


if __name__ == "__main__":
    main(sys.argv[1:])
