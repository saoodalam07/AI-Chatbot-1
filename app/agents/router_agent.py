import re
from typing import Optional

_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")

_SEARCH_KEYWORDS = ["find me", "show me", "looking for", "property in", "apartment in", "villa in", "أبحث عن", "أريد شقة"]
_MORTGAGE_KEYWORDS = ["mortgage", "loan", "ltv", "down payment", "afford", "قرض", "رهن عقاري"]
_VISA_KEYWORDS = ["golden visa", "residency", "visa", "تأشيرة ذهبية", "إقامة"]
_LEGAL_KEYWORDS = ["law", "rera", "ejari", "dispute", "fee", "escrow", "قانون", "إيجاري", "رسوم"]


def detect_language(text: str) -> str:
    arabic_chars = len(_ARABIC_RE.findall(text))
    return "ar" if arabic_chars > max(2, len(text) * 0.15) else "en"


def classify_intent(text: str) -> str:
    lower = text.lower()
    if any(k in lower for k in _MORTGAGE_KEYWORDS):
        return "mortgage_calculation"
    if any(k in lower for k in _VISA_KEYWORDS):
        return "golden_visa"
    if any(k in lower for k in _SEARCH_KEYWORDS):
        return "property_search"
    if any(k in lower for k in _LEGAL_KEYWORDS):
        return "legal_question"
    return "general"


def extract_budget(text: str) -> Optional[float]:
    """Pulls a plausible AED budget figure out of free text, e.g. '2 million', 'AED 1.5m', '750k'."""
    lower = text.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(million|m)\b", lower)
    if m:
        return float(m.group(1)) * 1_000_000
    m = re.search(r"(\d+(?:\.\d+)?)\s*k\b", lower)
    if m:
        return float(m.group(1)) * 1_000
    m = re.search(r"aed\s*(\d{5,})", lower)
    if m:
        return float(m.group(1))
    m = re.search(r"\b(\d{5,})\b", lower)
    if m:
        return float(m.group(1))
    return None


_KNOWN_AREAS = [
    "Dubai Marina", "Jumeirah Village Circle", "JVC", "Downtown Dubai", "Dubai Hills Estate",
    "Business Bay", "Arabian Ranches", "Palm Jumeirah", "Dubai Creek Harbour", "Emirates Hills",
]


def extract_area(text: str) -> Optional[str]:
    lower = text.lower()
    for area in _KNOWN_AREAS:
        if area.lower() in lower:
            return "Jumeirah Village Circle" if area == "JVC" else area
    return None


def extract_bedrooms(text: str) -> Optional[int]:
    lower = text.lower()
    if "studio" in lower:
        return 0
    m = re.search(r"(\d+)\s*(?:bed|bedroom|br)\b", lower)
    if m:
        return int(m.group(1))
    return None


class RouterAgent:
    def route(self, query: str, requested_language: str = "auto"):
        detected = detect_language(query)
        language = detected if requested_language == "auto" else requested_language
        intent = classify_intent(query)
        return language, intent
