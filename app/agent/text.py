"""
Text + number helpers shared by every agent module.

Everything here is written so the JavaScript twin (docs/assets/agent.js) produces *identical* output: no
locale-dependent formatting, round-half-up instead of Python's banker's rounding, and thousands separators
added by hand.
"""
import math
import re

_ARABIC_DIACRITICS = re.compile(r"[ؗ-ًؚ-ْٰۖ-ۭ]")
_DIGITS = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGITS.update({ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})
_ARABIC_RE = re.compile(r"[؀-ۿ]")


def normalize_arabic(text: str) -> str:
    text = _ARABIC_DIACRITICS.sub("", text)
    text = re.sub(r"[إأآا]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه")
    return text


def normalize(text: str) -> str:
    """Lower-case, Arabic-normalise, Arabic-Indic digits -> ASCII, drop thousands separators, squeeze spaces."""
    t = normalize_arabic(text.translate(_DIGITS).lower())
    t = t.replace("٫", ".").replace("٬", "")
    prev = None
    while prev != t:
        prev = t
        t = re.sub(r"(\d),(\d{3})(?!\d)", r"\1\2", t)
    return re.sub(r"\s+", " ", t).strip()


def detect_language(text: str) -> str:
    arabic_chars = len(_ARABIC_RE.findall(text))
    return "ar" if arabic_chars > max(2, len(text) * 0.15) else "en"


def rhu(x: float, nd: int = 0):
    """Round half up (same as the JS twin). Returns int when nd == 0."""
    f = 10 ** nd
    v = math.floor(x * f + 0.5) / f
    return int(v) if nd == 0 else v


def group_int(n: int) -> str:
    s = str(abs(int(n)))
    out = re.sub(r"(\d)(?=(\d{3})+$)", r"\1,", s)
    return ("-" if n < 0 else "") + out


def aed(n) -> str:
    return "AED " + group_int(rhu(n))


def num(x: float, nd: int = 1) -> str:
    """Fixed decimals, trailing zeros trimmed: 4.5 -> '4.5', 4.0 -> '4'."""
    s = "%.*f" % (nd, rhu(x, nd))
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def fmt(template: str, **kw) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(kw.get(m.group(1), m.group(0))), template)


def stem(token: str) -> str:
    if token.startswith("ال") and len(token) > 4:
        token = token[2:]
    if len(token) > 3 and token.endswith("s"):
        token = token[:-1]
    return token


def tokens(text: str):
    return re.findall(r"[\w؀-ۿ]+", normalize(text))
