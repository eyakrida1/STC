"""Export confirmed values: filled PDF on the blank form, Word document, JSON.

Only values an administrator has confirmed are written into the PDF and Word
files. The JSON contains everything, with its `reviewed` flag.
"""

from __future__ import annotations

import io
import json

import cv2
import numpy as np
from docx import Document
from docx.enum.table import WD_TABLE_DIRECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from PIL import Image, ImageDraw, ImageFont, features

from .engine import ROOT, SCALE, blank_page

FONT_PATH = ROOT / "assets" / "NotoSansArabic-Regular.ttf"
HAS_RAQM = features.check("raqm")
INK = np.array([20, 30, 110], dtype=np.float32)      # blue pen


def export_json(job: dict) -> bytes:
    return json.dumps(job, ensure_ascii=False, indent=2).encode("utf-8")


def display_value(field: dict) -> str:
    if field["kind"] == "checks":
        return "، ".join(field["value"])
    if field["kind"] == "code" and field["value"]:
        label = next((o["label"] for o in field["options"] if o["value"] == field["value"]), "")
        return field["value"] if label == field["value"] else f"{field['value']} - {label}"
    return str(field["value"])


def has_arabic(text: str) -> bool:
    return any("֐" <= c <= "ࣿ" or "יִ" <= c <= "ﻼ" for c in text)


def _text_options(text: str) -> tuple[str, dict]:
    """Arabic shaping happens exactly once: by Pillow (raqm) or by hand."""
    if HAS_RAQM:
        return text, {"direction": "rtl" if has_arabic(text) else "ltr"}
    if has_arabic(text):
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text)), {}
    return text, {}


def _font(size: int) -> ImageFont.FreeTypeFont:
    layout = ImageFont.Layout.RAQM if HAS_RAQM else ImageFont.Layout.BASIC
    return ImageFont.truetype(str(FONT_PATH), size, layout_engine=layout)


def _width(text: str, font) -> float:
    shaped, options = _text_options(text)
    return font.getlength(shaped, **options)


def _wrap(text: str, font, widths: list[int]) -> list[str] | None:
    """Greedy word wrap into lines of the given widths; None if it does not fit."""
    lines, current = [], ""
    for word in text.split():
        if len(lines) >= len(widths):
            return None
        candidate = f"{current} {word}".strip()
        if _width(candidate, font) <= widths[len(lines)]:
            current = candidate
            continue
        if current:
            lines.append(current)
        if len(lines) >= len(widths) or _width(word, font) > widths[len(lines)]:
            return None
        current = word
    if current:
        lines.append(current)
    return lines if len(lines) <= len(widths) else None


def _quad_size(points: np.ndarray) -> tuple[int, int]:
    width = max(np.linalg.norm(points[1] - points[0]), np.linalg.norm(points[2] - points[3]))
    height = max(np.linalg.norm(points[3] - points[0]), np.linalg.norm(points[2] - points[1]))
    return max(1, int(width)), max(1, int(height))


def _stamp(page: np.ndarray, layer: Image.Image, points: np.ndarray) -> None:
    """Warp a text layer (white on black) into a quad and print it in ink."""
    w, h = layer.size
    matrix = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), points)
    alpha = cv2.warpPerspective(np.asarray(layer), matrix, (page.shape[1], page.shape[0]))
    rows, cols = np.nonzero(alpha)
    a = (alpha[rows, cols].astype(np.float32) / 255.0)[:, None]
    page[rows, cols] = (page[rows, cols] * (1 - a) + INK * a).astype(np.uint8)


def _draw_line(draw, text: str, font, width: int, baseline: int) -> None:
    shaped, options = _text_options(text)
    if has_arabic(text):
        draw.text((width - 8, baseline), shaped, font=font, fill=255, anchor="rs", **options)
    else:
        draw.text((8, baseline), shaped, font=font, fill=255, anchor="ls", **options)


def _draw_text(page: np.ndarray, field: dict, text: str) -> bool:
    """Write text into a field. Returns False if it had to be cut."""
    quads = [np.float32(q) * SCALE for q in field["quads"]]
    sizes = [_quad_size(q) for q in quads]
    if field["kind"] == "box":
        width, height = sizes[0]
        for size in range(46, 13, -2):
            font = _font(size)
            step = int(size * 1.45)
            lines = _wrap(text, font, [width - 16] * max(1, height // step))
            if lines is not None:
                break
        fits = lines is not None
        if not fits:
            lines = [text[: max(10, width // 12)] + " …"]
        layer = Image.new("L", (width, height), 0)
        draw = ImageDraw.Draw(layer)
        top = max(0, (height - step * len(lines)) // 2) if height < 3 * step else 4
        for i, line in enumerate(lines):
            _draw_line(draw, line, font, width, min(height - 4, top + i * step + size))
        _stamp(page, layer, quads[0])
        return fits
    for size in range(44, 17, -2):
        font = _font(size)
        lines = _wrap(text, font, [w - 16 for w, _ in sizes])
        if lines is not None:
            break
    fits = lines is not None
    if not fits:
        lines = [text[: max(10, sizes[0][0] // 12)] + " …"]
    for line, quad, (width, height) in zip(lines, quads, sizes):
        layer = Image.new("L", (width, height), 0)
        # Dotted baselines sit 9 map units above the bottom of their region.
        baseline = height - (22 if field["kind"] == "line" else 14)
        if field["kind"] == "code":
            ImageDraw.Draw(layer).text((width // 2, height // 2), line, font=_font(min(size, height - 8)),
                                       fill=255, anchor="mm")
        else:
            _draw_line(ImageDraw.Draw(layer), line, font, width, baseline)
        _stamp(page, layer, quad)
    return fits


def _draw_cross(page: np.ndarray, quad) -> None:
    p = (np.float32(quad) * SCALE)
    centre = p.mean(axis=0)
    half = min(_quad_size(p)) * 0.38
    colour = tuple(int(c) for c in INK)
    for sx, sy in ((1, 1), (1, -1)):
        a = tuple(int(v) for v in centre - [half * sx, half * sy])
        b = tuple(int(v) for v in centre + [half * sx, half * sy])
        cv2.line(page, a, b, colour, 5, cv2.LINE_AA)


def render_page(page_job: dict) -> tuple[Image.Image, list[str]]:
    blank = blank_page(page_job["form_id"], page_job["form_page"])
    page = cv2.cvtColor(np.array(blank), cv2.COLOR_GRAY2RGB)
    cut = []
    for field in page_job["fields"]:
        if not field["reviewed"] or not field["value"]:
            continue
        if field["kind"] == "checks":
            for option, quad in zip(field["options"], field["quads"]):
                if option in field["value"]:
                    _draw_cross(page, quad)
        elif not _draw_text(page, field, str(field["value"])):
            cut.append(field["id"])
    return Image.fromarray(page), cut


def ordered_pages(job: dict) -> list[dict]:
    pages = [p for p in job["pages"] if p["recognised"]]
    keys = [(p["form_id"], p["form_page"]) for p in pages]
    if len(set(keys)) == len(keys):            # one copy of each: restore form order
        pages.sort(key=lambda p: (p["form_id"], p["form_page"]))
    return pages


def export_filled_pdf(job: dict) -> bytes:
    pages = ordered_pages(job)
    if not pages:
        raise ValueError("No recognised page to export.")
    images, cut = [], []
    for page in pages:
        image, too_long = render_page(page)
        images.append(image)
        cut.extend(too_long)
    if cut:                    # never silently lose text: add an annex page
        fields = {f["id"]: f for p in pages for f in p["fields"]}
        annex = Image.new("RGB", (2480, 3508), "white")
        draw = ImageDraw.Draw(annex)
        y = 200
        for field_id in cut:
            text = f"{fields[field_id]['label']}: {fields[field_id]['value']}"
            lines = []
            current = ""
            for word in text.split():
                if _width(f"{current} {word}", _font(40)) > 2150 and current:
                    lines.append(current)
                    current = word
                else:
                    current = f"{current} {word}".strip()
            for line in [*lines, current]:
                if y > 3350:
                    images.append(annex)
                    annex = Image.new("RGB", (2480, 3508), "white")
                    draw, y = ImageDraw.Draw(annex), 200
                shaped, options = _text_options(line)
                draw.text((2320, y), shaped, font=_font(40), fill="black", anchor="rs", **options)
                y += 64
            y += 40
        images.append(annex)
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:], resolution=300.0)
    return buffer.getvalue()


def _rtl(paragraph) -> None:
    properties = paragraph._p.get_or_add_pPr()
    properties.append(OxmlElement("w:bidi"))
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT        # "left" is the start side in bidi text
    for run in paragraph.runs:
        r = run._r.get_or_add_rPr()
        r.append(OxmlElement("w:rtl"))


def _clean_xml(text: str) -> str:
    return "".join(c for c in text if c in "\t\n" or ord(c) >= 32)


def export_docx(job: dict) -> bytes:
    document = Document()
    normal = document.styles["Normal"]
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:cs"), "Arial")
    for page in ordered_pages(job):
        heading = document.add_heading(f"{page['form_title']} - صفحة {page['form_page']}", level=1)
        _rtl(heading)
        rows = [f for f in page["fields"] if f["reviewed"] and f["value"]]
        if not rows:
            _rtl(document.add_paragraph("لا توجد بيانات مؤكدة في هذه الصفحة."))
            continue
        table = document.add_table(rows=0, cols=2)
        table.style = "Table Grid"
        table.table_direction = WD_TABLE_DIRECTION.RTL
        group = None
        for field in rows:
            if field["group"] != group:
                group = field["group"]
                if group:
                    cell = table.add_row().cells
                    merged = cell[0].merge(cell[1])
                    merged.text = group
                    _rtl(merged.paragraphs[0])
                    merged.paragraphs[0].runs[0].bold = True
            cells = table.add_row().cells
            cells[0].text = _clean_xml(field["label"])
            cells[1].text = _clean_xml(display_value(field))
            for cell in cells:
                _rtl(cell.paragraphs[0])
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
