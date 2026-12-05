"""Turn reviewed fields into a local dataset: test set now, fine-tuning data later.

Run after administrators confirm or correct values in the review UI. Only jobs
whose "These scans may be used to improve the reader" box was ticked at upload
are exported, and only fields with a confirmed, non-empty value. Each record
says what the reader first suggested (machine) and whether a person changed it
(corrected), so the corrections show where the reader is weak. The dataset stays
on this machine.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.engine import PageInk, blank_page, load_gray, save_png, segment_crop  # noqa: E402
from src.formmaps import FORMS  # noqa: E402

OUT = ROOT / "out"
DATASET = ROOT / "dataset"


def main() -> None:
    images_dir = DATASET / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    (DATASET / "masks").mkdir(exist_ok=True)
    records = []
    skipped = 0
    for result_file in sorted(OUT.glob("*/result.json")):
        job = json.loads(result_file.read_text(encoding="utf-8"))
        if not job.get("allow_training"):
            skipped += 1
            continue
        for page in job["pages"]:
            image = None
            for field in page["fields"]:
                # Only single-line text: one image must correspond to one transcription.
                if (not field.get("reviewed") or not field.get("value")
                        or field["kind"] not in {"line", "comb"} or len(field["quads"]) != 1):
                    continue
                if image is None:
                    image = load_gray(result_file.parent / page["image"])
                    ink = PageInk(blank_page(page["form_id"], page["form_page"]), image)
                    definitions = {f["key"]: f for f in
                                   FORMS[page["form_id"]]["pages"][page["form_page"] - 1].fields}
                # The same crop and ink mask the reader gets in the app, so a test is fair.
                crop, mask = segment_crop(ink, definitions[field["key"]], 0)
                name = f"{job['job_id']}_{field['id']}.png"
                save_png(images_dir / name, crop)
                save_png(DATASET / "masks" / name, mask)
                records.append({"image": f"images/{name}", "mask": f"masks/{name}", "text": field["value"],
                                "field": field["key"], "type": field["type"], "kind": field["kind"],
                                "form": page["form_id"], "job_id": job["job_id"],
                                "machine": field.get("machine_value", field["value"]),
                                "corrected": "machine_value" in field})
    manifest = DATASET / "manifest.jsonl"
    manifest.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8")
    print(f"Wrote {len(records)} reviewed field images to {manifest}")
    if skipped:
        print(f"{skipped} job(s) skipped: they were not marked as usable for improving the reader.")


if __name__ == "__main__":
    main()
