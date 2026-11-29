"""Swappable text recognition backends.

No document pixels are sent to a third party by this code.  The default
backend is the locally installed Tesseract (ara+fra+eng).  For real handwriting
an administrator can point OCR_ENDPOINT at a model running on the *same*
machine or private network; only that URL is ever contacted.
"""

from __future__ import annotations

import base64
import io
import ipaddress
import json
import os
import shutil
import subprocess
import urllib.request
from urllib.parse import urlparse

import cv2
import numpy as np
from PIL import Image


def prepare_crop(crop: np.ndarray) -> np.ndarray:
    """Upscale and clean a field crop before handing it to an OCR engine."""
    if crop.size == 0:
        return np.full((40, 200), 255, dtype=np.uint8)
    crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    bg = cv2.GaussianBlur(crop, (0, 0), 15)
    diff = cv2.absdiff(bg, crop)
    ink = (diff > 11).astype(np.uint8) * 255
    # Remove the printed dotted line itself, which otherwise reads as dashes.
    joined = cv2.morphologyEx(ink, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1)))
    long_strokes = cv2.morphologyEx(joined, cv2.MORPH_OPEN,
                                    cv2.getStructuringElement(cv2.MORPH_RECT, (35, 1)))
    clean = cv2.subtract(ink, long_strokes)
    # Tesseract expects dark ink on a light page.
    page = cv2.bitwise_not(clean)
    return cv2.copyMakeBorder(page, 24, 24, 24, 24,
                              cv2.BORDER_CONSTANT, value=255)


def prepare_mask(mask: np.ndarray) -> np.ndarray:
    """Use the template-subtracted ink mask: printed rules are already gone."""
    if mask.size == 0:
        return np.full((40, 200), 255, dtype=np.uint8)
    mask = cv2.resize(mask, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
    joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1)))
    long_strokes = cv2.morphologyEx(joined, cv2.MORPH_OPEN,
                                    cv2.getStructuringElement(cv2.MORPH_RECT, (45, 1)))
    clean = cv2.subtract(mask, long_strokes)
    page = cv2.bitwise_not(clean)
    return cv2.copyMakeBorder(page, 24, 24, 24, 24,
                              cv2.BORDER_CONSTANT, value=255)


def _png(crop: np.ndarray, mask: np.ndarray | None = None) -> bytes:
    prepared = prepare_mask(mask) if mask is not None else prepare_crop(crop)
    buffer = io.BytesIO()
    Image.fromarray(prepared).save(buffer, format="PNG")
    return buffer.getvalue()


class Backend:
    name = "base"

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None) -> dict:
        raise NotImplementedError


class ManualBackend(Backend):
    """Leaves the field empty for the administrator to type in the review UI."""

    name = "manual"

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None) -> dict:
        return {"text": "", "confidence": 0.0, "engine": self.name}


class TesseractBackend(Backend):
    name = "tesseract"

    def __init__(self, languages: str | None = None):
        self.languages = languages or os.environ.get("TESSERACT_LANG", "ara+fra+eng")

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None) -> dict:
        try:
            proc = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", self.languages,
                 "--psm", "7", "tsv"],
                input=_png(crop, mask), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=25, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return {"text": "", "confidence": 0.0, "engine": self.name,
                    "error": "tesseract unavailable"}
        words: list[tuple[float, str]] = []
        for line in proc.stdout.decode("utf-8", "replace").splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 12:
                continue
            text = parts[11].strip()
            if not text:
                continue
            try:
                conf = float(parts[10])
            except ValueError:
                conf = 0.0
            if conf > 0:
                words.append((conf, text))
        if not words:
            return {"text": "", "confidence": 0.0, "engine": self.name}
        # Tesseract returns RTL words in visual order; preserve its reading order.
        text = " ".join(word for _, word in words)
        confidence = float(sum(c for c, _ in words) / len(words) / 100.0)
        return {"text": text, "confidence": round(confidence, 3),
                "engine": self.name}


def is_private_endpoint(url: str) -> bool:
    """True only for plain http to localhost or a literal loopback/LAN address.

    Host *names* other than localhost are refused: a name such as
    10.evil.example.com can point anywhere.
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        parsed.port                                   # raises on a bad port
    except ValueError:
        return False
    if parsed.scheme != "http" or parsed.username or parsed.password:
        return False
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or any(address in network for network in LAN)


LAN = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HTTPBackend(Backend):
    """Local/private-network handwriting model, never a public cloud service."""

    name = "http"

    def __init__(self, endpoint: str | None = None):
        self.endpoint = endpoint or os.environ.get("OCR_ENDPOINT", "")
        if not is_private_endpoint(self.endpoint):
            raise ValueError("OCR_ENDPOINT must be http://localhost or a private IP address")

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None) -> dict:
        payload = json.dumps({
            "image": base64.b64encode(_png(crop)).decode(),
            "mask": base64.b64encode(_png(crop, mask)).decode() if mask is not None else None,
            "lang": lang,
        }).encode()
        request = urllib.request.Request(
            self.endpoint, data=payload, headers={"Content-Type": "application/json"})
        # No system proxy and no redirects: the scan must stay on this network.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
        try:
            # Models running without a GPU can need much longer than the default.
            timeout = float(os.environ.get("OCR_TIMEOUT", "60"))
            with opener.open(request, timeout=timeout) as response:
                data = json.loads(response.read().decode())
            return {"text": str(data.get("text", "")),
                    "confidence": float(data.get("confidence", 0.0)), "engine": self.name}
        except (OSError, ValueError, TypeError, AttributeError):
            return {"text": "", "confidence": 0.0, "engine": self.name,
                    "error": "handwriting server did not answer correctly"}


def build_backend(name: str | None = None, **kwargs) -> Backend:
    name = (name or os.environ.get("OCR_BACKEND", "auto")).lower()
    if name == "auto":
        name = "tesseract" if shutil.which("tesseract") else "manual"
    if name == "tesseract":
        return TesseractBackend(**kwargs)
    if name == "http":
        return HTTPBackend(**kwargs)
    if name == "manual":
        return ManualBackend()
    raise ValueError(f"Unknown OCR backend: {name}")
