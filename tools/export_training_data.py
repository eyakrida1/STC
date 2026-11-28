"""Turn reviewed fields into a local dataset for handwriting-model fine-tuning.

Run after administrators accept/correct values in the review UI. The manifest
contains only fields with a reviewed, non-empty value; no data leaves the machine.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.engine import load_gray, rectify, save_png  # noqa: E402

OUT = ROOT / "out"
DATASET = ROOT / "dataset"


def main() -> None:
    images_dir = DATASET / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for result_file in sorted(OUT.glob("*/result.json")):
        job = json.loads(result_file.read_text(encoding="utf-8"))
        for page in job["pages"]:
            image = None
            for field in page["fields"]:
                # Only single-line text: one image must correspond to one transcription.
                if (not field.get("reviewed") or not field.get("value")
                        or field["kind"] not in {"line", "comb"} or len(field["quads"]) != 1):
                    continue
                if image is None:
                    image = load_gray(result_file.parent / page["image"])
                name = f"{job['job_id']}_{field['id']}.png"
                save_png(images_dir / name, rectify(image, field["quads"][0]))
                records.append({"image": f"images/{name}", "text": field["value"],
                                "field": field["key"], "form": page["form_id"],
                                "job_id": job["job_id"]})
    manifest = DATASET / "manifest.jsonl"
    manifest.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8")
    print(f"Wrote {len(records)} reviewed field images to {manifest}")


if __name__ == "__main__":
    main()
