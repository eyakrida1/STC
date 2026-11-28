"""Write a few artificial filled scans to samples/ so the app can be tried at once."""

from __future__ import annotations

import json
import random

import cv2

from synthetic import ROOT, fill_page, scan_effect


def main() -> None:
    folder = ROOT / "samples"
    folder.mkdir(exist_ok=True)
    for form_id, pages in (("04", 4), ("08", 3), ("17", 2)):
        truth = {}
        for number in range(1, pages + 1):
            rng = random.Random(f"demo-{form_id}-{number}")
            clean, values = fill_page(form_id, number, rng, 0.6)
            name = f"sample_{form_id}_p{number}.jpg"
            cv2.imencode(".jpg", scan_effect(clean, rng, turns=0),
                         [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tofile(str(folder / name))
            truth[name] = values
        (folder / f"truth_{form_id}.json").write_text(
            json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Artificial samples written to {folder}")


if __name__ == "__main__":
    main()
