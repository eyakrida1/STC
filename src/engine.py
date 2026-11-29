"""Recognise each scanned page, line it up with its blank form and find new ink.

1. every page is matched against every blank page (ORB features + homography),
2. the match is accepted only if the blank form's own print is really there,
3. each mapped field is nudged into place locally and the printed template is
   masked out, so only ink added by a person remains.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageSequence

from .formmaps import FORMS

ROOT = Path(__file__).resolve().parents[1]
BLANKS = ROOT / "blank_forms"

SCALE = 2                  # reference pixels per field-map unit
MATCH_SIDE = 1754          # long side used for feature matching
SCAN_SIDE = 3508           # long side of a 300 dpi A4 page
MAX_PAGES = 40
MIN_INLIERS = 30
QUICK_POINTS, SHORTLIST = 1200, 12
MIN_COVERAGE = 0.50        # share of the blank form's print found in the scan
INK_LEVEL = 145            # darker than this = pen on white paper
MARK_LEVEL = 105           # tick boxes are shaded grey, so a mark must be darker
MIN_AREA = {"line": 220, "box": 220, "comb": 60, "code": 60, "checks": 90, "cell": 60, "mark": 60}
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def _limit(image: np.ndarray, side: int = SCAN_SIDE) -> np.ndarray:
    factor = side / max(image.shape)
    if factor >= 1:
        return image
    return cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)


def read_pages(path: str | Path) -> list[np.ndarray]:
    """All pages of a PDF or image file as greyscale arrays."""
    path = Path(path)
    suffix = path.suffix.lower()
    pages: list[np.ndarray] = []
    if suffix == ".pdf":
        with pymupdf.open(path) as document:
            if document.page_count > MAX_PAGES:
                raise ValueError(f"The PDF has more than {MAX_PAGES} pages. Split it first.")
            for page in document:
                zoom = SCAN_SIDE / max(page.rect.width, page.rect.height)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom),
                                      colorspace=pymupdf.csGRAY, alpha=False)
                array = np.frombuffer(pix.samples, dtype=np.uint8)
                pages.append(array.reshape(pix.height, pix.stride)[:, :pix.width].copy())
    elif suffix in IMAGE_TYPES:
        if suffix in {".tif", ".tiff"}:
            try:
                with Image.open(path) as document:
                    for number, frame in enumerate(ImageSequence.Iterator(document), 1):
                        if number > MAX_PAGES:
                            raise ValueError(f"The TIFF has more than {MAX_PAGES} pages. Split it first.")
                        pages.append(_limit(np.array(frame.convert("L"))))
            except OSError:
                pages = []
        else:
            image = load_gray(path)
            pages = [_limit(image)] if image is not None else []
    if not pages:
        raise ValueError(f"Could not read any page from {path.name}")
    return pages


def load_gray(path) -> np.ndarray | None:
    """Like cv2.imread, but also works with accented or Arabic folder names on Windows."""
    try:
        return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    except (OSError, cv2.error):
        return None


def save_png(path, image: np.ndarray) -> None:
    ok, data = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("Could not encode a page image")
    data.tofile(str(path))


# ------------------------------------------------------------------ identification
def _features(image: np.ndarray):
    factor = MATCH_SIDE / max(image.shape)
    small = cv2.resize(image, None, fx=factor, fy=factor,
                       interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC)
    orb = cv2.ORB_create(nfeatures=5000, fastThreshold=10)
    points, descriptors = orb.detectAndCompute(small, None)
    if descriptors is not None:                          # strongest points first
        order = np.argsort([-p.response for p in points], kind="stable")
        points, descriptors = [points[i] for i in order], descriptors[order]
    return np.float32([p.pt for p in points]), descriptors, factor


@lru_cache(maxsize=None)
def blank_page(form_id: str, number: int) -> np.ndarray:
    name = FORMS[form_id]["pages"][number - 1].ref
    image = load_gray(BLANKS / name)
    if image is None:
        raise FileNotFoundError(f"Missing blank page {name}")
    image.setflags(write=False)
    return image


@lru_cache(maxsize=None)
def _blank_features(form_id: str, number: int):
    return _features(blank_page(form_id, number))


def _coverage(blank: np.ndarray, aligned: np.ndarray) -> float:
    size = (blank.shape[1] // 4, blank.shape[0] // 4)
    printed = cv2.resize(blank, size, interpolation=cv2.INTER_AREA) < 200
    scan = (cv2.resize(aligned, size, interpolation=cv2.INTER_AREA) < 215).astype(np.uint8)
    scan = cv2.dilate(scan, np.ones((5, 5), np.uint8)) > 0
    return float(scan[printed].mean()) if printed.any() else 0.0


def match_page(scan: np.ndarray, form_id: str | None = None) -> dict:
    """Find which blank page this is. Returns recognised=False if none fits."""
    points, descriptors, factor = _features(scan)
    result = {"recognised": False, "form_id": None, "form_page": None, "coverage": 0.0, "inliers": 0}
    if descriptors is None or len(points) < MIN_INLIERS:
        return result
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pages = [(fid, page.number) for fid, form in FORMS.items()
             if not form_id or fid == form_id for page in form["pages"]]

    def good_matches(query, fid, number):
        pairs = matcher.knnMatch(query, _blank_features(fid, number)[1], k=2)
        return [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]

    batches = [pages]
    if len(pages) > SHORTLIST:
        # Quick pass with the strongest points only, then match the likeliest pages
        # fully. The remaining pages are tried only if none of those fits.
        quick = descriptors[:QUICK_POINTS]
        pages = sorted(pages, key=lambda p: len(good_matches(quick, *p)), reverse=True)
        batches = [pages[:SHORTLIST], pages[SHORTLIST:]]
    best = None
    for batch in batches:
        candidates = []
        for fid, number in batch:
            blank_points, _, blank_factor = _blank_features(fid, number)
            good = good_matches(descriptors, fid, number)
            if len(good) >= MIN_INLIERS:
                candidates.append((len(good), fid, number, good, blank_points, blank_factor))
        candidates.sort(key=lambda c: c[0], reverse=True)
        for count, fid, number, good, blank_points, blank_factor in candidates[:6]:
            if best and count < best[0]:
                break
            source = np.float32([points[m.queryIdx] for m in good])
            target = np.float32([blank_points[m.trainIdx] for m in good])
            homography, mask = cv2.findHomography(source, target, cv2.RANSAC, 3.0)
            if homography is None:
                continue
            inliers = int(mask.sum())
            if inliers < MIN_INLIERS or (best and inliers <= best[0]):
                continue
            blank = blank_page(fid, number)
            full = np.diag([1 / blank_factor, 1 / blank_factor, 1]) @ homography @ np.diag([factor, factor, 1])
            aligned = cv2.warpPerspective(scan, full, (blank.shape[1], blank.shape[0]),
                                          flags=cv2.INTER_CUBIC, borderValue=255)
            coverage = _coverage(blank, aligned)
            if coverage >= MIN_COVERAGE:
                best = (inliers, fid, number, coverage, aligned)
        if best:
            break
    if best:
        inliers, fid, number, coverage, aligned = best
        result.update(recognised=True, form_id=fid, form_page=number, inliers=inliers,
                      coverage=round(coverage, 3),
                      aligned=_straighten(blank_page(fid, number), aligned))
    return result


# Pages that are only an empty table: there is no printed text to recognise them by.
GRID_PAGES = {("20", 2), ("21", 2)}
GRID_COVERAGE = 0.80


def _table_corners(image: np.ndarray) -> np.ndarray | None:
    """Four corners of the largest ruled table, clockwise from the top left."""
    dark = cv2.adaptiveThreshold(image, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 51, 15)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    hull = cv2.convexHull(max(contours, key=lambda c: np.prod(cv2.boundingRect(c)[2:])))
    if cv2.contourArea(hull) < 0.25 * image.size:
        return None
    corners = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
    if len(corners) != 4:
        return None
    corners = corners.reshape(4, 2).astype(np.float32)
    centre = corners.mean(axis=0)
    corners = corners[np.argsort(np.arctan2(*(corners - centre).T[::-1]))]
    return np.roll(corners, -int(np.argmin(corners.sum(axis=1))), axis=0)


def match_grid(scan: np.ndarray, form_id: str, number: int) -> dict | None:
    """Align a table-only page by its outer border. Only call this when something
    else (the page before it, or the administrator) says which form it belongs to."""
    if (form_id, number) not in GRID_PAGES:
        return None
    blank = blank_page(form_id, number)
    source, target = _table_corners(scan), _table_corners(blank)
    if source is None or target is None:
        return None
    best = None
    for turn in range(4):                       # the scan may be sideways or upside down
        matrix = cv2.getPerspectiveTransform(np.roll(source, turn, axis=0), target)
        aligned = cv2.warpPerspective(scan, matrix, (blank.shape[1], blank.shape[0]),
                                      flags=cv2.INTER_CUBIC, borderValue=255)
        coverage = _coverage(blank, aligned)
        if coverage >= GRID_COVERAGE and (best is None or coverage > best[0]):
            best = (coverage, aligned)
    if best is None:
        return None
    return {"recognised": True, "form_id": form_id, "form_page": number, "inliers": 0,
            "coverage": round(best[0], 3), "aligned": _straighten(blank, best[1])}


def _straighten(blank: np.ndarray, aligned: np.ndarray, tile: int = 220, reach: int = 40) -> np.ndarray:
    """Remove bending that one homography cannot: match small tiles of printed
    content, fit a smooth displacement field to them and resample the scan."""
    height, width = blank.shape
    points, shifts = [], []
    for y in range(0, height - tile + 1, tile * 3 // 5):
        for x in range(0, width - tile + 1, tile * 3 // 5):
            patch = blank[y:y + tile, x:x + tile]
            if (patch < 190).mean() < 0.012:
                continue
            sx, sy = max(0, x - reach), max(0, y - reach)
            search = aligned[sy:y + tile + reach, sx:x + tile + reach]
            scores = cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED)
            _, score, _, (px, py) = cv2.minMaxLoc(scores)
            on_edge = px in (0, scores.shape[1] - 1) or py in (0, scores.shape[0] - 1)
            if score < 0.35 or on_edge:
                continue
            points.append((x + tile / 2, y + tile / 2))
            shifts.append((sx + px - x, sy + py - y))
    if len(points) < 20:
        return aligned
    points, shifts = np.array(points), np.array(shifts, dtype=np.float64)

    def basis(xy):
        u, v = xy[:, 0] / width * 2 - 1, xy[:, 1] / height * 2 - 1
        return np.stack([u ** i * v ** (d - i) for d in range(5) for i in range(d + 1)], axis=1)

    design, weights = basis(points), np.ones(len(points))
    ridge = 0.02 * np.eye(design.shape[1])
    for _ in range(6):                       # re-weight so wrong matches drop out
        coefficients = np.linalg.solve(design.T @ (design * weights[:, None]) + ridge,
                                       design.T @ (shifts * weights[:, None]))
        error = np.linalg.norm(design @ coefficients - shifts, axis=1)
        weights = 1.0 / (1.0 + (error / 2.5) ** 4)
    # Evaluate on a coarse grid, then interpolate to full size. Clamping to the area
    # that has matches avoids wild extrapolation near empty margins.
    low, high = points.min(axis=0), points.max(axis=0)
    gx, gy = np.meshgrid(np.linspace(0, width - 1, 80), np.linspace(0, height - 1, 110))
    grid = np.stack([np.clip(gx, low[0], high[0]).ravel(), np.clip(gy, low[1], high[1]).ravel()], axis=1)
    field = np.clip(basis(grid) @ coefficients, -reach, reach).reshape(110, 80, 2).astype(np.float32)
    matrix = np.float32([[79 / (width - 1), 0, 0], [0, 109 / (height - 1), 0]])
    dense = cv2.warpAffine(field, matrix, (width, height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                           borderMode=cv2.BORDER_REPLICATE)
    xs, ys = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    return cv2.remap(aligned, xs + dense[..., 0], ys + dense[..., 1], cv2.INTER_CUBIC,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=255)


# ------------------------------------------------------------------ ink detection
def field_quads(field: dict) -> list[list[tuple]]:
    if field["kind"] == "checks":
        return [option["quad"] for option in field["options"]]
    return field["segments"]


class PageInk:
    """Finds ink that was added on top of one blank page."""

    def __init__(self, blank: np.ndarray, aligned: np.ndarray):
        self.blank, self.aligned = blank, aligned
        kernel = np.ones((11, 11), np.uint8)
        self.printed = cv2.dilate((blank < 205).astype(np.uint8), kernel)
        self.thin_print = cv2.dilate((blank < 205).astype(np.uint8), np.ones((3, 3), np.uint8))
        self.dark_print = cv2.dilate((blank < MARK_LEVEL).astype(np.uint8), np.ones((5, 5), np.uint8))

    def _offset(self, x0, y0, x1, y1) -> tuple[int, int]:
        """Small local correction for paper that is bent or unevenly scanned."""
        height, width = self.blank.shape
        bx0, by0 = max(0, x0 - 28), max(0, y0 - 28)
        bx1, by1 = min(width, x1 + 28), min(height, y1 + 28)
        sx0, sy0 = max(0, bx0 - 14), max(0, by0 - 14)
        sx1, sy1 = min(width, bx1 + 14), min(height, by1 + 14)
        patch = self.blank[by0:by1, bx0:bx1]
        search = self.aligned[sy0:sy1, sx0:sx1]
        if patch.size == 0 or patch.std() <= 8:
            return 0, 0
        scores = cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED)
        _, score, _, position = cv2.minMaxLoc(scores)
        if score <= 0.25:
            return 0, 0
        return sx0 + position[0] - bx0, sy0 + position[1] - by0

    def region(self, quad, kind: str, shrink: int = 0):
        """(added-ink mask, offset, bbox) for one quad given in map units."""
        height, width = self.blank.shape
        points = np.array(quad, dtype=np.float32) * SCALE
        x0, y0 = np.maximum(points.min(axis=0).astype(int), 0)
        x1 = int(min(points[:, 0].max(), width))
        y1 = int(min(points[:, 1].max(), height))
        x0, y0 = int(x0), int(y0)
        dx, dy = self._offset(x0, y0, x1, y1)
        box_w, box_h = x1 - x0, y1 - y0
        patch = np.full((box_h, box_w), 255, np.uint8)
        ax0, ay0 = max(0, x0 + dx), max(0, y0 + dy)
        ax1, ay1 = min(width, x1 + dx), min(height, y1 + dy)
        patch[ay0 - y0 - dy:ay1 - y0 - dy, ax0 - x0 - dx:ax1 - x0 - dx] = self.aligned[ay0:ay1, ax0:ax1]
        level, printed = (MARK_LEVEL, self.dark_print) if kind == "checks" else (INK_LEVEL, self.printed)
        inside = np.zeros((box_h, box_w), np.uint8)
        cv2.fillConvexPoly(inside, (points - [x0, y0]).astype(np.int32), 1)
        if shrink:
            inside = cv2.erode(inside, np.ones((2 * shrink + 1,) * 2, np.uint8),
                               borderType=cv2.BORDER_CONSTANT, borderValue=0)
        added = ((patch < level) & (printed[y0:y1, x0:x1] == 0) & (inside > 0)).astype(np.uint8)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(added, 8)
        keep = np.zeros(count, bool)
        for index in range(1, count):
            _, _, w, h, area = stats[index]
            keep[index] = area >= 30 and not (h <= 5 and w > 40)
        return (keep[labels] * 255).astype(np.uint8), (dx, dy), (x0, y0, x1, y1)

    def inspect(self, field: dict) -> dict:
        kind = field["kind"]
        if kind == "checks":
            mode = "cell" if field.get("cell") else "checks"
            ticks, areas = [], []
            for option in field["options"]:
                mask, _, _ = self.region(option["quad"], "text" if mode == "cell" else "checks")
                area = int((mask > 0).sum())
                size = max(1, mask.size)
                areas.append(area)
                if area >= MIN_AREA[mode] and (mode == "cell" or area / size >= 0.015):
                    ticks.append(option["value"])
            return {"written": bool(ticks), "ticked": ticks, "ink": sum(areas)}
        mode = "mark" if field.get("type") == "mark" or field.get("small") else kind
        shrink = 7 if kind == "code" else 0
        areas = [int((self.region(q, "text", shrink)[0] > 0).sum()) for q in field["segments"]]
        used = [i for i, area in enumerate(areas) if area >= MIN_AREA[mode] * (0.5 if i else 1)]
        return {"written": bool(used), "segments": used, "ink": sum(areas)}


def rectify(image: np.ndarray, quad, offset=(0, 0), border: int = 255) -> np.ndarray:
    """Cut a (possibly tilted) field region out of an aligned page."""
    points = np.array(quad, dtype=np.float32) * SCALE + np.float32(offset)
    width = int(round(max(np.linalg.norm(points[1] - points[0]), np.linalg.norm(points[2] - points[3]))))
    height = int(round(max(np.linalg.norm(points[3] - points[0]), np.linalg.norm(points[2] - points[1]))))
    target = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    matrix = cv2.getPerspectiveTransform(points, target)
    return cv2.warpPerspective(image, matrix, (width, height), flags=cv2.INTER_LINEAR, borderValue=border)


def segment_crop(ink: PageInk, field: dict, index: int):
    """(image crop, added-ink crop) of one segment, for reading it.

    The reading mask removes only a thin margin around the print: the wide margin
    used for detection would cut the bottom off letters written on a dotted line.
    """
    quad = field["segments"][index]
    _, offset, _ = ink.region(quad, "text")
    strokes = ((ink.aligned < 160) & (ink.thin_print == 0)).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(strokes)
    keep = stats[:, cv2.CC_STAT_AREA] >= 12
    keep[0] = False
    mask = rectify((keep[labels] * 255).astype(np.uint8), quad, offset, 0)
    if field["kind"] == "code":                       # drop the printed cell border
        mask[:7], mask[-7:], mask[:, :7], mask[:, -7:] = 0, 0, 0, 0
    return rectify(ink.aligned, quad, offset), mask


def text_lines(crop: np.ndarray, mask: np.ndarray):
    """Split a large writing box into single text lines for the reader."""
    rows = (mask > 0).sum(axis=1) > 0
    spans, start = [], None
    for y, used in enumerate([*rows, False]):
        if used and start is None:
            start = y
        elif not used and start is not None:
            if spans and start - spans[-1][1] <= 6:
                spans[-1][1] = y
            else:
                spans.append([start, y])
            start = None
    spans = [(a, b) for a, b in spans if b - a >= 12]
    if len(spans) <= 1:
        return [(crop, mask)]
    return [(crop[max(0, a - 8): b + 8], mask[max(0, a - 8): b + 8]) for a, b in spans]
