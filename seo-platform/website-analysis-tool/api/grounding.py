"""Number grounding for AI text: every figure the model states must come from
the crawl data it was given.

The AI review and the chat both send the model a packed JSON digest of the
crawl and tell it never to invent numbers. A prompt is not a guarantee, so
this module checks the reply: a number in the reply is grounded when the
same value appears anywhere in the digest, or when it is a percentage that
two numbers in the same sentence produce (for example "40 of 94 images
(43%)"). URLs and paths are ignored, since their digits are not claims.
"""
from __future__ import annotations

import re

# A number token: 1,234 or 1234 or 12.5, optionally followed by %. Digits
# glued to letters ("h1", "utf8", "4xx") are not counted as figures.
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![\w])(\s?%)?")
_URLISH = re.compile(r"https?://\S+|(?<![\w])/[\w\-./?=&%#]*")
_YEAR = range(1990, 2101)
# Numbers that are labels, not claims: the scale of a score ("20/100") and
# common HTTP status codes ("return 404", "a 301 redirect").
_ALWAYS_OK = {100.0} | {float(c) for c in (200, 301, 302, 303, 307, 308, 400, 401, 403, 404, 410, 429, 500, 502, 503, 504)}


def _value(m: re.Match) -> float:
    whole = m.group(1).replace(",", "")
    return float(f"{whole}.{m.group(2)}") if m.group(2) else float(whole)


def numbers_in(text: str) -> list[tuple[str, float, bool]]:
    """(token as written, value, is_percent) for each figure in the text."""
    t = _URLISH.sub(" ", text or "")
    return [(m.group(0).strip(), _value(m), bool(m.group(3))) for m in _NUM.finditer(t)]


def data_numbers(packed: str) -> set[float]:
    """Every numeric value in the digest the model was given."""
    out = set()
    for m in _NUM.finditer(packed or ""):
        v = _value(m)
        out.add(v)
        if 0 < v < 1:  # a ratio such as 0.43 grounds "43%"
            out.add(round(v * 100))
    return out


def _percent_ok(v: float, same_text: list[float]) -> bool:
    for a in same_text:
        for b in same_text:
            if b and a <= b and abs(100 * a / b - v) <= 1:
                return True
    return False


def ungrounded(text: str, data: set[float]) -> list[str]:
    """Figures in the text that the digest does not support, in order, unique."""
    found = numbers_in(text)
    plain = [v for _, v, pct in found if not pct]
    bad = []
    for tok, v, pct in found:
        if v in data or v in _ALWAYS_OK:
            continue
        if not pct and v == int(v) and int(v) in _YEAR:
            continue
        if pct and _percent_ok(v, plain):
            continue
        if tok not in bad:
            bad.append(tok)
    return bad
