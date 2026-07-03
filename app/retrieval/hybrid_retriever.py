import json
from typing import List

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize as sk_normalize

from app.config import BM25_WEIGHT, CORPUS_PATH, DENSE_WEIGHT, EMBEDDING_DIM, TOP_K
from app.retrieval.bm25_retriever import BM25Retriever, normalize_arabic


def load_chunks() -> List[dict]:
    with open(CORPUS_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)
    chunks = []
    for entry in raw:
        for lang in ("en", "ar"):
            chunks.append(
                {
                    "id": f"{entry['id']}__{lang}",
                    "doc_id": entry["id"],
                    "title": entry[f"title_{lang}"],
                    "source": entry["source"],
                    "text": entry[f"text_{lang}"],
                    "language": lang,
                    "tags": entry.get("tags", []),
                }
            )
    return chunks


class HybridRetriever:
    def __init__(self):
        self.chunks = load_chunks()
        self.chunks_by_id = {c["id"]: c for c in self.chunks}
        self.bm25 = BM25Retriever(self.chunks)

        texts = [normalize_arabic(c["text"].lower()) for c in self.chunks]
        self.vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=20000)
        tfidf = self.vectorizer.fit_transform(texts)
        n_components = max(min(EMBEDDING_DIM, tfidf.shape[0] - 1, tfidf.shape[1] - 1), 2)
        self.svd = TruncatedSVD(n_components=n_components, random_state=42)
        self._matrix = sk_normalize(self.svd.fit_transform(tfidf))

    def _embed(self, text: str) -> np.ndarray:
        vec = self.vectorizer.transform([normalize_arabic(text.lower())])
        return sk_normalize(self.svd.transform(vec))[0]

    def search(self, query: str, top_k: int = TOP_K, language_filter: str = None) -> List[dict]:
        bm25_results = self.bm25.search(query, top_k=max(top_k * 4, 20))
        bm25_scores = {c["id"]: s for c, s in bm25_results}

        q_vec = self._embed(query)
        dense_scores = {c["id"]: float(self._matrix[i] @ q_vec) for i, c in enumerate(self.chunks)}

        def norm(d):
            if not d:
                return {}
            lo, hi = min(d.values()), max(d.values())
            if hi - lo < 1e-9:
                return {k: 0.0 for k in d}
            return {k: (v - lo) / (hi - lo) for k, v in d.items()}

        bm25_n, dense_n = norm(bm25_scores), norm(dense_scores)
        results = []
        for cid in set(bm25_n) | set(dense_n):
            chunk = self.chunks_by_id[cid]
            if language_filter and chunk["language"] != language_filter:
                continue
            hybrid = BM25_WEIGHT * bm25_n.get(cid, 0) + DENSE_WEIGHT * dense_n.get(cid, 0)
            results.append(
                {
                    **chunk,
                    "bm25_score": round(bm25_scores.get(cid, 0.0), 4),
                    "dense_score": round(dense_scores.get(cid, 0.0), 4),
                    "hybrid_score": round(hybrid, 4),
                }
            )
        results.sort(key=lambda r: r["hybrid_score"], reverse=True)
        if not results and language_filter:
            return self.search(query, top_k, None)
        return results[:top_k]
