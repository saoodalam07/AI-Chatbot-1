"""
Tools the agent can call. Each takes plain arguments and returns plain data (JSON-serialisable); the planner decides
which to run, the executor records every call in the trace, and the verifier later checks that every figure in the
final answer came out of one of these.
"""
import json
from typing import Dict, List, Optional

from app.agent import finance as F
from app.agent.text import normalize, rhu, stem, tokens


class Catalog:
    """Listings + helpers (area statistics, per-listing derived metrics)."""

    def __init__(self, listings: List[Dict]):
        self.listings = listings
        self.by_id = {l["id"]: l for l in listings}
        self._stats: Dict[str, Dict] = {}
        for area in {l["area"] for l in listings}:
            rows = [l for l in listings if l["area"] == area]
            self._stats[area] = {
                "area": area,
                "listings": len(rows),
                "avg_price_per_sqft_aed": rhu(sum(r["price_aed"] / r["size_sqft"] for r in rows) / len(rows)),
                "avg_yield_pct": rhu(sum(r["yield_est_pct"] for r in rows) / len(rows), 2),
                "avg_service_charge_per_sqft_aed": rhu(sum(r["service_charge_per_sqft"] for r in rows) / len(rows), 1),
                "min_price_aed": min(r["price_aed"] for r in rows),
                "max_price_aed": max(r["price_aed"] for r in rows),
                "ready": sum(1 for r in rows if r["status"] == "ready"),
                "off_plan": sum(1 for r in rows if r["status"] == "off-plan"),
            }

    @property
    def areas(self) -> List[str]:
        return sorted(self._stats)

    def area_stats(self, area: str) -> Optional[Dict]:
        return self._stats.get(area)

    def enrich(self, l: Dict) -> Dict:
        st = self._stats[l["area"]]
        ppsf = l["price_aed"] / l["size_sqft"]
        service_annual = l["service_charge_per_sqft"] * l["size_sqft"]
        rent = l["price_aed"] * l["yield_est_pct"] / 100
        return {
            **l,
            "price_per_sqft_aed": rhu(ppsf),
            "vs_area_avg_pct": rhu((ppsf / st["avg_price_per_sqft_aed"] - 1) * 100, 1),
            "service_annual_aed": rhu(service_annual),
            "rent_annual_est_aed": rhu(rent),
            "net_yield_est_pct": rhu((rent - service_annual) / l["price_aed"] * 100, 2),
        }


# ------------------------------------------------------------------ search
def search_properties(cat: Catalog, C: Dict, budget=None, area=None, bedrooms=None, bedrooms_op="exact", type_=None,
                      status=None, top_k=5) -> Dict:
    """Structured search with a visible relaxation ladder — it never silently widens the criteria."""
    relaxed: List[Dict] = []
    beds, op, bud, typ, stat = bedrooms, bedrooms_op, budget, type_, status

    def run():
        rows = cat.listings
        if bud is not None:
            rows = [r for r in rows if r["price_aed"] <= bud]
        if beds is not None:
            rows = [r for r in rows if (r["bedrooms"] == beds if op == "exact" else r["bedrooms"] >= beds)]
        if area:
            rows = [r for r in rows if r["area"] == area]
        if typ:
            rows = [r for r in rows if r["type"] == typ]
        if stat:
            rows = [r for r in rows if r["status"] == stat]
        return rows

    rows = run()
    if not rows and beds is not None and op == "exact":
        op = "min"
        relaxed.append({"kind": "beds", "beds": beds})
        rows = run()
    if not rows and bud is not None:
        for pct in C["budget_stretch_steps_pct"]:
            bud = rhu(budget * (1 + pct / 100))
            rows = run()
            if rows:
                relaxed.append({"kind": "budget", "pct": pct, "budget": bud})
                break
        if not rows:
            bud = budget
    if not rows and (typ or stat):
        typ, stat = None, None
        rows = run()
        if rows:
            relaxed.append({"kind": "type"})
    if not rows:
        relaxed = []
    rows = sorted(rows, key=lambda r: (-r["yield_est_pct"], r["price_aed"], r["id"]))
    items = [cat.enrich(r) for r in rows[:top_k]]
    alternatives: List[Dict] = []
    if not items:
        pool = [r for r in cat.listings if (not area or r["area"] == area)]
        pool = sorted(pool, key=lambda r: (abs(r["price_aed"] - budget) if budget else r["price_aed"], r["id"]))
        alternatives = [cat.enrich(r) for r in pool[:3]]
    return {
        "items": items, "total": len(rows), "relaxed": relaxed, "alternatives": alternatives,
        "effective": {"budget": bud, "bedrooms_op": op, "type": typ, "status": stat},
        "criteria": {"budget": budget, "area": area, "bedrooms": bedrooms, "bedrooms_op": bedrooms_op, "type": type_, "status": status},
    }


def area_insights(cat: Catalog, area: str) -> Optional[Dict]:
    return cat.area_stats(area)


def compare_listings(cat: Catalog, ids: List[str], C: Dict, income=None, debt=0, first=True) -> Dict:
    rows = []
    for i in ids:
        e = cat.enrich(cat.by_id[i])
        offplan = e["status"] == "off-plan"
        ltv = F.ltv_for(e["price_aed"], first, offplan, C)
        loan = e["price_aed"] * ltv
        e["min_cash_aed"] = rhu(F._upfront(e["price_aed"], loan, C))
        if income:
            cap = max(income * C["dbr_max"] - debt, 0)
            e["income_ok"] = loan <= F.loan_for_payment(cap, C["default_rate_pct"], C["default_tenor_years"])
        rows.append(e)

    def best(key, low=True):
        target = (min if low else max)(r[key] for r in rows)
        return next(r["id"] for r in rows if r[key] == target)  # ties: first listed wins

    return {
        "rows": rows,
        "best": {
            "price": best("price_aed"), "price_per_sqft": best("price_per_sqft_aed"),
            "net_yield": best("net_yield_est_pct", low=False), "size": best("size_sqft", low=False),
            "min_cash": best("min_cash_aed"),
        },
    }


# ------------------------------------------------------------------ law retrieval with an honest relevance gate
def retrieve_law(retriever, C: Dict, stopwords, query: str, language: str, doc_hints: List[str], top_k=3) -> Dict:
    """
    Min-max normalised hybrid scores always give the best chunk 1.0 — even for nonsense — so they cannot tell
    "relevant" from "least irrelevant". Relevance here is the fraction of the question's content words that actually
    occur in the chunk (title + text + tags); chunks below the threshold are dropped. Goals that map to one law
    (fees, visa, LTV) additionally pull that section in deterministically, flagged `routed`.
    """
    q = [stem(t) for t in tokens(query) if t not in stopwords and not t.isdigit() and len(t) > 2]
    q = list(dict.fromkeys(q))
    ranked = retriever.search(query, top_k=12, language_filter=language)
    chosen: List[Dict] = []
    seen = set()

    def coverage(chunk):
        if not q:
            return 0.0
        words = {stem(t) for t in tokens(chunk["title"] + " " + chunk["text"] + " " + " ".join(chunk.get("tags", [])))}
        return sum(1 for w in q if w in words) / len(q)

    for doc_id in doc_hints:
        chunk = next((c for c in retriever.chunks if c["doc_id"] == doc_id and c["language"] == language), None) or \
            next((c for c in retriever.chunks if c["doc_id"] == doc_id), None)
        if chunk and chunk["id"] not in seen:
            seen.add(chunk["id"])
            chosen.append({**chunk, "relevance": rhu(coverage(chunk), 2), "routed": True})
    scored = []
    for c in ranked:
        cov = coverage(c)
        if cov >= C["relevance_min_coverage"] and c["id"] not in seen:
            scored.append((cov, c["hybrid_score"], c))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]["id"]))
    for cov, _, c in scored:
        if len(chosen) >= top_k:
            break
        seen.add(c["id"])
        chosen.append({**c, "relevance": rhu(cov, 2), "routed": False})
    return {"citations": chosen[:max(top_k, len(doc_hints))], "query_terms": q}


# ------------------------------------------------------------------ hand-off
def build_handoff(session, cat: Catalog, qualified: bool, summary_text: str) -> Dict:
    shortlist = [cat.enrich(cat.by_id[i]) for i in session.shortlist if i in cat.by_id]
    focus = cat.enrich(cat.by_id[session.focus_id]) if session.focus_id in cat.by_id else None
    return {
        "profile": {k: v for k, v in session.profile.items() if v is not None},
        "shortlist": [{k: s[k] for k in ("id", "title", "area", "price_aed", "bedrooms", "status")} for s in shortlist],
        "focus": ({k: focus[k] for k in ("id", "title", "area", "price_aed", "bedrooms", "status")} if focus else None),
        "last_calc": session.last_calc,
        "contact": dict(session.contact),
        "qualified": qualified,
        "turns": session.turn_count,
        "summary": summary_text,
    }
