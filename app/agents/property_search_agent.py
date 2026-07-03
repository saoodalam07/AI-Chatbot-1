"""
Property search agent.

Deliberately NOT semantic/vector search: property listings are structured
records with hard constraints (budget ceiling, minimum bedrooms, area,
off-plan tolerance), and a buyer asking for "a 2BR under AED 2M in JVC"
wants exact filtering, not "properties that are semantically similar to
this sentence." This agent runs plain filtering + ranking over a JSON
dataset, kept entirely separate from the legal-text retrieval agent even
though both get invoked from the same conversation turn.
"""
import json
from typing import List, Optional

from app.config import LISTINGS_PATH


def load_listings() -> List[dict]:
    with open(LISTINGS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


class PropertySearchAgent:
    def __init__(self):
        self.listings = load_listings()

    def search(
        self,
        max_budget_aed: Optional[float] = None,
        min_bedrooms: Optional[int] = None,
        area: Optional[str] = None,
        property_type: Optional[str] = None,
        status: Optional[str] = None,  # "ready" | "off-plan"
        top_k: int = 5,
    ) -> List[dict]:
        results = self.listings

        if max_budget_aed is not None:
            results = [r for r in results if r["price_aed"] <= max_budget_aed]
        if min_bedrooms is not None:
            results = [r for r in results if r["bedrooms"] >= min_bedrooms]
        if area:
            results = [r for r in results if area.lower() in r["area"].lower()]
        if property_type:
            results = [r for r in results if r["type"].lower() == property_type.lower()]
        if status:
            results = [r for r in results if r["status"] == status]

        # Rank by rental yield (best value for the constraints given) as a
        # reasonable default ordering for an investment-minded buyer.
        results = sorted(results, key=lambda r: r["yield_est_pct"], reverse=True)
        return results[:top_k]

    def area_stats(self, area: str) -> Optional[dict]:
        matches = [r for r in self.listings if area.lower() in r["area"].lower()]
        if not matches:
            return None
        avg_price_per_sqft = sum(r["price_aed"] / r["size_sqft"] for r in matches) / len(matches)
        avg_yield = sum(r["yield_est_pct"] for r in matches) / len(matches)
        avg_service_charge = sum(r["service_charge_per_sqft"] for r in matches) / len(matches)
        return {
            "area": area,
            "listings_count": len(matches),
            "avg_price_per_sqft_aed": round(avg_price_per_sqft, 0),
            "avg_yield_pct": round(avg_yield, 2),
            "avg_service_charge_per_sqft_aed": round(avg_service_charge, 1),
        }
