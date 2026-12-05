"""Small text helpers shared by the readers, the review flags and the evaluation tool.

Nothing here changes what a reader returned in a way that hides an error: the
helpers either compare texts or describe what looks wrong with an answer.
"""

from __future__ import annotations

import re
import unicodedata

EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# Letters that differ only by a hamza, a dot or a final form: scoring ignores them,
# because a reviewer reads past them while a wrong letter is a real error.
LETTER_FOLDS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي",
                              "ؤ": "و", "ة": "ه", "ک": "ك", "ی": "ي"})


def fold_arabic(text: str) -> str:
    """Normal form for comparing readings: no vowel marks, tatweel, hamza variants."""
    text = unicodedata.normalize("NFKC", str(text or "")).replace("ـ", "")
    text = "".join(c for c in text if unicodedata.category(c) not in {"Mn", "Cf"})
    return " ".join(text.translate(EASTERN_DIGITS).translate(LETTER_FOLDS).split()).casefold()


def plain(text: str) -> str:
    """Spacing and Unicode form only: the strict comparison."""
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).split())


def distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1]


def difference(a: str, b: str) -> float:
    """0 = the same, 1 = nothing in common (edit distance over the longer text)."""
    a, b = fold_arabic(a), fold_arabic(b)
    if not a and not b:
        return 0.0
    return distance(a, b) / max(len(a), len(b))


def looks_repetitive(text: str) -> bool:
    """A model stuck in a loop repeats a short piece: 'كلمة كلمة كلمة' or 'ببببب'."""
    compact = re.sub(r"\s+", " ", text)
    return bool(re.search(r"(\S{2,10}?)(?:\s?\1){3,}", compact)
                or re.search(r"([^\d\W])\1{5,}", compact))


def size_problem(text: str, ink_width: int, ink_height: int) -> str:
    """Describe an answer whose length does not fit the writing, or ''.

    Handwriting is roughly one letter per half a line height. This is a rough
    screen, so it only fires far outside that range.
    """
    letters = len(re.sub(r"\s", "", text))
    if ink_width <= 0 or ink_height <= 0:
        return ""
    aspect = ink_width / ink_height
    if letters > 2 + 7 * aspect:
        return "much longer than the writing in the scan"
    if letters <= 1 and aspect > 5:
        return "much shorter than the writing in the scan"
    return ""


def token_confidence(logprobs: list[float]) -> tuple[float, float]:
    """(mean, lowest) probability of the tokens a model produced."""
    import math
    if not logprobs:
        return 0.0, 0.0
    probabilities = [math.exp(min(0.0, value)) for value in logprobs]
    return sum(probabilities) / len(probabilities), min(probabilities)
