"""Scans in, reviewable job (plain JSON) out."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .engine import (MAX_PAGES, PageInk, SCALE, blank_page, match_grid, match_page,
                     read_pages,
                     save_png, segment_crop, text_lines)
from .formmaps import FORMS
from .ocr_backends import Backend, build_backend
from .validate import check_value

READ_KINDS = {"line", "box", "comb", "code"}
# Below this reader confidence a value is shown as "check carefully".
DOUBT_BELOW = 0.45


def new_job_id() -> str:
    return uuid.uuid4().hex[:16]


def _read_field(backend: Backend, ink: PageInk, field: dict, segments: list[int], uid: str) -> dict:
    texts, scores, errors = [], [], []
    numeric = field["type"] in ("date", "number", "cin", "phone") or (
        field["kind"] == "code" and all(o["value"].isdigit() for o in field["options"]))
    lang = "num" if numeric and backend.name in ("tesseract", "ai") else "ara"
    warnings = []
    for index in segments:
        crop, mask = segment_crop(ink, field, index)
        pieces = text_lines(crop, mask) if field["kind"] == "box" else [(crop, mask)]
        for piece, piece_mask in pieces:
            result = backend.recognize(piece, lang, uid, piece_mask, field["kind"])
            if result.get("error"):
                errors.append(result["error"])
            for flag in result.get("flags") or ([result["warning"]] if result.get("warning") else []):
                warnings.append(flag)
            if result.get("text", "").strip():
                texts.append(result["text"].strip())
                scores.append(float(result.get("confidence", 0.0)))
    value = " ".join(texts)
    if field["kind"] == "code":
        value = value.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).strip(" .:|")
        if value not in {option["value"] for option in field["options"]}:
            value = ""          # never guess an option the form does not have
    return {"value": value, "confidence": round(sum(scores) / len(scores), 3) if value and scores else 0.0,
            "errors": errors, "warnings": list(dict.fromkeys(warnings))[:2]}


def _field_entry(page_number: int, field: dict) -> dict:
    entry = {"id": f"p{page_number}.{field['key']}", "key": field["key"], "kind": field["kind"],
             "label": field["label"], "french": field.get("french", ""), "group": field["group"],
             "type": field["type"], "value": [] if field["kind"] == "checks" else "",
             "confidence": 0.0, "source": "empty", "reviewed": False, "issues": [],
             "doubtful": False}
    if field["kind"] == "checks":
        entry["multi"] = field["multi"]
        entry["options"] = [o["value"] for o in field["options"]]
        entry["quads"] = [o["quad"] for o in field["options"]]
    else:
        entry["quads"] = field["segments"]
        if field["kind"] == "code":
            entry["options"] = field["options"]
    return entry


def process_page(scan, number: int, directory: Path, backend: Backend,
                 form_id: str | None = None, previous: dict | None = None) -> dict:
    match = match_page(scan, form_id)
    if not match["recognised"]:
        # A table-only page is placed by the page before it, or by the chosen form.
        guesses = []
        if previous and previous["recognised"]:
            guesses.append((previous["form_id"], previous["form_page"] + 1))
        if form_id:
            guesses += [(form_id, page.number) for page in FORMS[form_id]["pages"]]
        for guess in guesses:
            found = match_grid(scan, *guess)
            if found:
                match = found
                break
    image_name = f"page-{number}.png"
    page = {"n": number, "image": image_name, "recognised": match["recognised"],
            "form_id": match["form_id"], "form_page": match["form_page"],
            "coverage": match["coverage"], "inliers": match["inliers"], "fields": []}
    if not match["recognised"]:
        save_png(directory / image_name, scan)
        page.update(form_title="Unrecognised page",
                    size=[scan.shape[1] // SCALE, scan.shape[0] // SCALE])
        return page
    aligned = match["aligned"]
    blank = blank_page(match["form_id"], match["form_page"])
    save_png(directory / image_name, aligned)
    form = FORMS[match["form_id"]]
    page.update(form_title=form["title"], size=[blank.shape[1] // SCALE, blank.shape[0] // SCALE])
    ink = PageInk(blank, aligned)
    for field in form["pages"][match["form_page"] - 1].fields:
        entry = _field_entry(number, field)
        found = ink.inspect(field)
        entry["ink"] = found["ink"]
        if found["written"]:
            if field["kind"] == "checks":
                entry["value"] = found["ticked"]
                entry["source"] = "checkbox"
                entry["confidence"] = 0.9
                if not field["multi"] and len(found["ticked"]) > 1:
                    entry["issues"] = ["more than one box is marked"]
                    entry["confidence"] = 0.3
            else:
                read = _read_field(backend, ink, field, found["segments"], entry["id"])
                entry.update(value=read["value"], confidence=read["confidence"],
                             source="ocr" if read["value"] else "unread")
                entry["issues"] = []
                if read["value"]:
                    tidy, entry["issues"] = check_value(entry, read["value"])
                    if not entry["issues"]:
                        entry["value"] = tidy         # e.g. 5/3/2021 -> 05/03/2021
                entry["issues"] += read["warnings"]
                entry["doubtful"] = bool(entry["issues"] or read["errors"]) or (
                    bool(read["value"]) and read["confidence"] < DOUBT_BELOW)
                if read["errors"]:
                    entry["issues"].append("reader error: " + read["errors"][0])
        page["fields"].append(entry)
    return page


def process_files(paths: list[str | Path], directory: str | Path, backend: Backend | None = None,
                  form_id: str | None = None, job_id: str | None = None,
                  allow_training: bool = False) -> dict:
    """Process one or several scan files into a job stored in `directory`.

    allow_training records that the administrator confirmed the scan may be used
    to improve the reader (written consent, or invented data). Nothing is exported
    for training without it.
    """
    backend = backend or build_backend()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if form_id and form_id not in FORMS:
        raise ValueError("Unknown form")
    pages, sources = [], []
    for path in paths:
        for source_page, scan in enumerate(read_pages(path), 1):
            if len(pages) >= MAX_PAGES:
                raise ValueError(f"At most {MAX_PAGES} pages per job.")
            page = process_page(scan, len(pages) + 1, directory, backend, form_id,
                                pages[-1] if pages else None)
            page.update(source=Path(path).name, source_page=source_page)
            pages.append(page)
        sources.append(Path(path).name)
    job = {"job_id": job_id or new_job_id(), "created": datetime.now(timezone.utc).isoformat(),
           "source_files": sources, "allow_training": bool(allow_training), "backend": getattr(backend, "label", backend.name), "pages": pages,
           "warnings": warnings_for(pages)}
    write_job(job, directory)
    return job


def warnings_for(pages: list[dict]) -> list[str]:
    warnings = []
    seen: dict[str, set[int]] = {}
    for page in pages:
        if not page["recognised"]:
            warnings.append(f"Page {page['n']} ({page['source']}) matches no known form. "
                            "Nothing was extracted from it.")
            continue
        seen.setdefault(page["form_id"], set()).add(page["form_page"])
    for form_id, numbers in seen.items():
        total = len(FORMS[form_id]["pages"])
        missing = sorted(set(range(1, total + 1)) - numbers)
        if missing:
            warnings.append(f"Form {form_id}: page(s) {', '.join(map(str, missing))} of {total} "
                            "were not in this upload.")
    return warnings


def write_job(job: dict, directory: str | Path) -> Path:
    target = Path(directory) / "result.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, target)
    return target
