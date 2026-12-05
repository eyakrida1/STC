"""Swappable text recognition backends.

No document pixels are sent to a third party by this code.  The default
backend is the locally installed Tesseract (ara+fra+eng).  For real handwriting
an administrator can point OCR_ENDPOINT at a model running on the *same*
machine or private network; only that URL is ever contacted.
"""

from __future__ import annotations

import base64
import functools
import io
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import cv2
import numpy as np
from PIL import Image

from .reading import (EASTERN_DIGITS, difference, looks_repetitive, size_problem,
                      token_confidence)


PREP_MODES = ("raw", "sharp", "clean")


def prepare_natural(crop: np.ndarray, mask: np.ndarray | None = None,
                    mode: str = "raw", upscale: float = 1.0) -> np.ndarray:
    """Image for AI readers: the scan itself in grey, cut close to the writing.

    No black-and-white conversion and no denoising: AI readers lose the dots and
    thin strokes that tell Arabic letters apart. Modes (compare them with
    tools/compare_readers.py before changing the default):

    raw    the scan as it is (default)
    sharp  a mild unsharp mask, the only cleaning step a study found to help
    clean  grey shades kept only near the added ink, so printed rules are gone
    """
    if crop.size == 0:
        return np.full((64, 200), 255, dtype=np.uint8)
    if mask is not None and mask.any():
        rows, cols = np.nonzero(mask)
        if mode == "clean":
            near_ink = cv2.dilate(mask, np.ones((7, 7), np.uint8)) > 0
            crop = np.where(near_ink, crop, 255).astype(np.uint8)
        crop = crop[max(0, rows.min() - 16): rows.max() + 17,
                    max(0, cols.min() - 16): cols.max() + 17]
    if mode == "sharp":
        blurred = cv2.GaussianBlur(crop, (0, 0), 1.5)
        crop = cv2.addWeighted(crop, 1.5, blurred, -0.5, 0)
    if upscale and abs(upscale - 1.0) > 0.01:
        crop = cv2.resize(crop, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    pad_y = max(8, (64 - crop.shape[0] + 1) // 2)
    return cv2.copyMakeBorder(crop, pad_y, pad_y, 8, 8, cv2.BORDER_CONSTANT, value=255)


def ink_extent(mask: np.ndarray | None) -> tuple[int, int]:
    """(width, height) in pixels of the added ink in a field crop."""
    if mask is None or not mask.any():
        return 0, 0
    rows, cols = np.nonzero(mask)
    return int(cols.max() - cols.min() + 1), int(rows.max() - rows.min() + 1)


def prepare_mask(mask: np.ndarray) -> np.ndarray:
    """Black ink on white, from the template-subtracted mask (printed rules gone)."""
    if mask.size == 0:
        return np.full((64, 200), 255, dtype=np.uint8)
    return cv2.copyMakeBorder(cv2.bitwise_not(mask), 24, 24, 24, 24,
                              cv2.BORDER_CONSTANT, value=255)


def prepare_gray(crop: np.ndarray, mask: np.ndarray | None) -> np.ndarray:
    """Image for Tesseract: the added ink in its original grey shades, trimmed.

    A black-and-white, three-times enlarged version loses most Arabic letter shapes.
    """
    if crop.size == 0:
        return np.full((40, 200), 255, dtype=np.uint8)
    scale = 2.0
    if mask is not None and mask.any():
        rows, cols = np.nonzero(mask)
        near_ink = cv2.dilate(mask, np.ones((5, 5), np.uint8)) > 0
        crop = np.where(near_ink, crop, 255).astype(np.uint8)
        crop = crop[max(0, rows.min() - 6): rows.max() + 7, max(0, cols.min() - 6): cols.max() + 7]
        scale = float(np.clip(90 / (rows.max() - rows.min() + 1), 0.7, 2.3))
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(crop, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)


@functools.lru_cache(maxsize=1)
def tesseract_languages() -> frozenset[str]:
    try:
        proc = subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                              timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return frozenset()
    return frozenset((proc.stdout + proc.stderr).decode("utf-8", "replace").split())


def _png(image: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    return buffer.getvalue()


class Backend:
    name = "base"

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None,
                  kind: str = "line") -> dict:
        raise NotImplementedError


class ManualBackend(Backend):
    """Leaves the field empty for the administrator to type in the review UI."""

    name = "manual"

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None,
                  kind: str = "line") -> dict:
        return {"text": "", "confidence": 0.0, "engine": self.name}


class TesseractBackend(Backend):
    """Printed or very neat text only.

    Text is read as Arabic; if that is unsure, it is also read as French and the
    surer answer is kept. Pass lang="num" for dates and numbers. Setting
    TESSERACT_LANG forces one language setting for everything.
    """

    name = "tesseract"
    SURE = 0.75

    def __init__(self, languages: str | None = None):
        self.languages = languages or os.environ.get("TESSERACT_LANG", "")

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None,
                  kind: str = "line") -> dict:
        installed = tesseract_languages()
        if not installed:
            return self._failed("tesseract unavailable")
        if self.languages:
            attempts = [self.languages]
        elif lang == "num" and installed & {"eng", "fra"}:
            attempts = ["eng" if "eng" in installed else "fra"]
        elif "ara" not in installed:
            return self._failed("the Arabic language pack for Tesseract is not installed "
                                "(package tesseract-data-ara or tesseract-ocr-ara)")
        else:
            attempts = ["ara"] + (["fra"] if "fra" in installed else [])
        png = _png(prepare_gray(crop, mask))
        best = {"text": "", "confidence": 0.0, "engine": self.name}
        for languages in attempts:
            result = self._run(png, languages)
            if result.get("error"):
                return result
            if result["text"] and (not best["text"] or result["confidence"] > best["confidence"]):
                best = result
            if best["text"] and best["confidence"] >= self.SURE:
                break
        return best

    def _failed(self, message: str) -> dict:
        return {"text": "", "confidence": 0.0, "engine": self.name, "error": message}

    def _run(self, png: bytes, languages: str) -> dict:
        try:
            proc = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", languages, "--psm", "7", "tsv"],
                input=png, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=25, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return self._failed("tesseract unavailable")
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
                  field_id: str = "", mask: np.ndarray | None = None,
                  kind: str = "line") -> dict:
        payload = json.dumps({
            "image": base64.b64encode(_png(prepare_natural(crop, mask))).decode(),
            "mask": base64.b64encode(_png(prepare_mask(mask))).decode() if mask is not None else None,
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


AI_URL = "http://127.0.0.1:8080"
# The wording the Nuqta model was trained with (see its model card).
AI_PROMPT = ("Transcribe the Arabic text in this image exactly as written. Include only the "
             "diacritics (tashkeel) that are visible in the image.")
DIGITS_HINT = " The text is a number, date or phone number written with digits."
# Digits, date and phone separators, or nothing: a grammar keeps a model from adding words.
DIGITS_GRAMMAR = r'root ::= [0-9٠-٩۰-۹./:+ -]{0,24}'
# A field rarely needs more than a few dozen words; a hard limit stops loops.
MAX_TOKENS = {"comb": 32, "code": 16, "line": 96, "box": 128}
# Two readings that differ by more than this share of their letters are flagged.
DISAGREE = 0.35


class LocalModelBackend(Backend):
    """An AI vision model served by llama.cpp (llama-server) on this network.

    Start it with tools/start_reader.sh. Options (environment variable or argument):

    OCR_VLM_PREP      raw | sharp | clean: how the crop is prepared (default raw)
    OCR_VLM_UPSCALE   enlarge crops by this factor (default 1)
    OCR_VLM_GRAMMAR   1: digit fields may only contain digits and separators
    OCR_VLM_URL2      a second, smaller reader (tools/start_reader.sh small);
                      fields where the two disagree are flagged for review
    """

    name = "ai"

    def __init__(self, url: str | None = None, prep: str | None = None,
                 upscale: float | None = None, grammar: bool | None = None,
                 second: str | None = None):
        self.url = (url or os.environ.get("OCR_VLM_URL") or AI_URL).rstrip("/")
        if not is_private_endpoint(self.url):
            raise ValueError("OCR_VLM_URL must be http://localhost or a private IP address")
        self.prompt = os.environ.get("OCR_VLM_PROMPT") or AI_PROMPT
        self.timeout = float(os.environ.get("OCR_TIMEOUT", "300"))
        self.prep = prep or os.environ.get("OCR_VLM_PREP", "raw")
        if self.prep not in PREP_MODES:
            raise ValueError("OCR_VLM_PREP must be one of: " + ", ".join(PREP_MODES))
        self.upscale = float(upscale if upscale is not None else os.environ.get("OCR_VLM_UPSCALE", "1"))
        self.grammar = (os.environ.get("OCR_VLM_GRAMMAR") == "1") if grammar is None else grammar
        self.second: LocalModelBackend | None = None
        second = os.environ.get("OCR_VLM_URL2") if second is None else second
        if second:
            self.second = LocalModelBackend(second, prep=self.prep, upscale=self.upscale,
                                            grammar=self.grammar, second="")
        self.model = ""
        self.count = self.failures = 0

    @property
    def label(self) -> str:
        name = f"AI reader ({self.model})" if self.model else "AI reader"
        return name + (" + second reader" if self.second else "")

    def _open(self, path: str, payload: dict | None = None, timeout: float = 3) -> dict:
        request = urllib.request.Request(
            self.url + path, data=None if payload is None else json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        # No system proxy and no redirects: the scan must stay on this network.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
        with opener.open(request, timeout=timeout) as response:
            return json.loads(response.read().decode())

    def status(self) -> str:
        """"ready", "loading" or "off"."""
        try:
            self._open("/health")
            name = str(self._open("/v1/models")["data"][0]["id"])
        except urllib.error.HTTPError as exc:
            return "loading" if exc.code == 503 else "off"
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return "off"
        self.model = name.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".gguf")[:80]
        if self.second and self.second.status() != "ready":
            self.second = None           # a missing second reader must not stop the first
        return "ready"

    def _ask(self, image: np.ndarray, lang: str, kind: str) -> dict:
        """One question to the model. Returns text, finish reason and token probabilities."""
        numeric = lang == "num"
        data = base64.b64encode(_png(image)).decode()
        payload = {
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}},
                {"type": "text", "text": self.prompt + (DIGITS_HINT if numeric else "")}]}],
            "temperature": 0, "top_k": 1, "max_tokens": MAX_TOKENS.get(kind, 96),
            "logprobs": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if numeric and self.grammar:
            payload["grammar"] = DIGITS_GRAMMAR
        try:
            reply = self._open("/v1/chat/completions", payload, self.timeout)
        except urllib.error.HTTPError as exc:
            if exc.code not in (400, 422, 500) or not ("grammar" in payload or "logprobs" in payload):
                raise
            # This llama.cpp build refuses an option: drop it and carry on without it.
            payload.pop("grammar", None)
            payload.pop("logprobs", None)
            self.grammar = False
            reply = self._open("/v1/chat/completions", payload, self.timeout)
        choice = reply["choices"][0]
        try:
            logprobs = [float(t["logprob"]) for t in choice["logprobs"]["content"]]
        except (KeyError, TypeError, ValueError):
            logprobs = []
        return {"text": choice["message"]["content"] or "",
                "cut_off": choice.get("finish_reason") == "length", "logprobs": logprobs}

    def recognize(self, crop: np.ndarray, lang: str = "ara",
                  field_id: str = "", mask: np.ndarray | None = None,
                  kind: str = "line") -> dict:
        empty = {"text": "", "confidence": 0.0, "engine": self.name}
        if self.failures >= 3:          # do not wait again and again for a dead server
            return {**empty, "error": "the AI reader stopped answering"}
        image = prepare_natural(crop, mask, self.prep, self.upscale)
        started = time.monotonic()
        try:
            answer = self._ask(image, lang, kind)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            self.failures += 1
            return {**empty, "error": "the AI reader did not answer"}
        self.failures = 0
        self.count += 1
        print(f"AI reader: piece {self.count} read in {time.monotonic() - started:.1f} s",
              file=sys.stderr, flush=True)
        raw = clean_answer(answer["text"])
        text = raw.translate(EASTERN_DIGITS) if lang == "num" else raw
        mean, lowest = token_confidence(answer["logprobs"])
        # Without token probabilities there is no real estimate: stay neutral.
        confidence = round(0.5 * mean + 0.5 * lowest, 3) if answer["logprobs"] else 0.5
        extent = ink_extent(mask)
        if extent == (0, 0):                     # no ink mask: judge by the whole crop
            extent = (image.shape[1], image.shape[0])
        flags = self._flags(text, lang, extent, answer["cut_off"])
        alt = ""
        if self.second and text:
            try:
                alt = clean_answer(self.second._ask(image, lang, kind)["text"])
                if lang == "num":
                    alt = alt.translate(EASTERN_DIGITS)
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                alt = ""
            if alt and difference(text, alt) > DISAGREE:
                flags.append(f"the second reader read «{alt}»: compare with the scan")
        if flags:
            confidence = min(confidence, 0.2)
        result = {"text": text, "confidence": confidence, "engine": self.name}
        if flags:
            result["warning"] = flags[0]
            result["flags"] = flags
        if alt:
            result["alt"] = alt
        return result if text else empty

    @staticmethod
    def _flags(text: str, lang: str, extent: tuple[int, int], cut_off: bool) -> list[str]:
        """What looks wrong with an answer. Only a screen: a person still decides."""
        flags = []
        if not text:
            return flags
        width, height = extent
        if cut_off:
            flags.append("the reader ran out of space: the answer may be cut off or repeating")
        elif lang != "num" and looks_repetitive(text):
            flags.append("the answer repeats itself: compare it with the scan carefully")
        else:
            problem = size_problem(text, width, height)
            if problem:
                flags.append(f"the answer is {problem}: compare it with the scan carefully")
        if lang == "num" and re.search(r"[^\W\d_]", text):
            flags.append("letters in a field that should hold digits")
        return flags


def clean_answer(text: str) -> str:
    """Drop what is not transcription: thinking blocks, code fences, dotted rules."""
    text = re.sub(r"<think>.*?</think>", " ", text, flags=re.S)
    text = re.sub(r"```[a-z]*", " ", text)
    text = re.sub(r"(?:\.\s?){4,}|…{2,}|_{3,}", " ", text)
    return " ".join(text.split())


def build_backend(name: str | None = None, **kwargs) -> Backend:
    name = (name or os.environ.get("OCR_BACKEND", "auto")).lower()
    if name in ("auto", "ai"):
        reader = LocalModelBackend()
        status = reader.status()
        if status == "ready":
            return reader
        if status == "loading":
            raise ValueError("The AI reader is still loading its model. Wait a minute and try again.")
        if name == "ai":
            raise ValueError("The AI reader is not running. In a second terminal run: "
                             "bash tools/start_reader.sh")
        name = "tesseract" if shutil.which("tesseract") else "manual"
    if name == "tesseract":
        return TesseractBackend(**kwargs)
    if name == "http":
        return HTTPBackend(**kwargs)
    if name == "manual":
        return ManualBackend()
    raise ValueError(f"Unknown OCR backend: {name}")
