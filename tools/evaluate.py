"""Measure form recognition and writing/tick detection on synthetic scans.

    python3 tools/evaluate.py            # 3 rounds over every mapped page
    python3 tools/evaluate.py 1 18,19    # 1 round, only forms 18 and 19
"""

from __future__ import annotations

import random
import sys
import time
from collections import Counter

from synthetic import FORMS, fill_page, scan_effect

from src.engine import PageInk, blank_page, match_grid, match_page


def main(rounds: int = 3, only: set[str] | None = None) -> None:
    total = Counter()
    per_form: dict[str, Counter] = {}
    problems: Counter = Counter()
    started = time.time()
    for round_no in range(rounds):
        for form_id, form in FORMS.items():
            if only and form_id not in only:
                continue
            stats = per_form.setdefault(form_id, Counter())
            for page in form["pages"]:
                rng = random.Random(f"{round_no}-{form_id}-{page.number}")
                share = (0.0, 0.5, 0.8)[round_no % 3]
                clean, truth = fill_page(form_id, page.number, rng, share)
                scan = scan_effect(clean, rng)
                match = match_page(scan)
                if not match["recognised"]:
                    # Table-only pages: as in the app, the page before names the form.
                    found = match_grid(scan, form_id, page.number)
                    if found:
                        match = found
                        stats["by_order"] += 1
                stats["pages"] += 1
                if (match["form_id"], match["form_page"]) != (form_id, page.number):
                    problems[f"page {form_id}/{page.number} -> {match['form_id']}/{match['form_page']}"] += 1
                    continue
                stats["identified"] += 1
                ink = PageInk(blank_page(form_id, page.number), match["aligned"])
                for field in page.fields:
                    found = ink.inspect(field)
                    expected = field["key"] in truth
                    if expected:
                        stats["filled"] += 1
                        if field["kind"] == "checks":
                            ok = set(found.get("ticked", [])) == set(truth[field["key"]])
                        else:
                            ok = found["written"]
                        stats["found"] += ok
                        if not ok:
                            problems[f"missed {form_id}/{page.number} {field['kind']} {field['key']}"] += 1
                    else:
                        stats["empty"] += 1
                        if found["written"]:
                            stats["false"] += 1
                            problems[f"false {form_id}/{page.number} {field['kind']} {field['key']}"] += 1
    print("form  pages identified | filled found | empty falsely-filled")
    for form_id, s in per_form.items():
        total.update(s)
        print(f"{form_id:>4}  {s['pages']:>5} {s['identified']:>10} | {s['filled']:>6} {s['found']:>5} |"
              f" {s['empty']:>5} {s['false']:>6}")
    s = total
    print(f" all  {s['pages']:>5} {s['identified']:>10} | {s['filled']:>6} {s['found']:>5} |"
          f" {s['empty']:>5} {s['false']:>6}")
    print(f"{s['by_order']} table-only pages placed using the page order")
    print(f"{(time.time() - started) / max(1, s['pages']):.1f} s per page")
    for text, count in problems.most_common(30):
        print(f"  {count}x {text}")


if __name__ == "__main__":
    args = sys.argv[1:]
    main(int(args[0]) if args else 3, set(args[1].split(",")) if len(args) > 1 else None)
