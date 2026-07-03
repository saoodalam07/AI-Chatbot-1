import re
from typing import List, Tuple

from rank_bm25 import BM25Okapi

_ARABIC_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
_TOKEN_RE = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)


def normalize_arabic(text: str) -> str:
    text = _ARABIC_DIACRITICS.sub("", text)
    text = re.sub(r"[إأآا]", "ا", text)
    text = re.sub(r"ى", "ي", text)
    text = re.sub(r"ة", "ه", text)
    return text


def tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall(normalize_arabic(text.lower()))


class BM25Retriever:
    def __init__(self, chunks):
        self.chunks = chunks
        self._tokenized = [tokenize(c["text"] + " " + c["title"]) for c in chunks]
        self._bm25 = BM25Okapi(self._tokenized)

    def search(self, query: str, top_k: int = 10) -> List[Tuple[dict, float]]:
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(zip(self.chunks, scores), key=lambda x: x[1], reverse=True)
        return ranked[:top_k]
