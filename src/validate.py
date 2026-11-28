"""Field-type aware checks.

Values are normalised conservatively (digits, spacing, date punctuation). Nothing
is silently removed or guessed: problems are reported to the administrator.
"""

from __future__ import annotations

import re
from datetime import date

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalise(value: str) -> str:
    text = str(value or "").translate(ARABIC_DIGITS).replace("ـ", "")
    text = re.sub(r"[‎‏‪-‮⁦-⁩]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def check_value(field: dict, value: str) -> tuple[str, list[str]]:
    """Return (normalised value, list of problems)."""
    text = normalise(value)
    kind = field.get("type", "text")
    if not text:
        return text, []
    if kind == "date":
        compact = text.replace(" ", "")
        match = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", compact)
        iso = re.fullmatch(r"(\d{4})[./-](\d{1,2})[./-](\d{1,2})", compact)
        if match or iso:
            parts = [int(p) for p in (match or iso).groups()]
            day, month, year = parts if match else parts[::-1]
            try:
                date(year, month, day)
            except ValueError:
                return text, ["this date does not exist"]
            return f"{day:02d}/{month:02d}/{year:04d}", []
        return text, ["date should look like DD/MM/YYYY"]
    if kind in {"cin", "phone"}:
        compact = re.sub(r"[ .-]", "", text)
        if re.fullmatch(r"\d{8}", compact) or (kind == "phone" and re.fullmatch(r"\+216\d{8}", compact)):
            return compact, []
        return text, ["expected 8 digits"]
    if kind == "number":
        compact = text.replace(" ", "")
        if re.fullmatch(r"\d+([.,]\d+)?", compact):
            return compact, []
        return text, ["expected a number"]
    return text, []
