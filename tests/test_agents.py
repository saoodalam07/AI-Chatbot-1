import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.calculation_agent import (
    compute_golden_visa_eligibility,
    compute_mortgage_eligibility,
    compute_rental_yield,
    compute_transaction_costs,
)
from app.agents.property_search_agent import PropertySearchAgent
from app.agents.router_agent import classify_intent, detect_language, extract_bedrooms, extract_budget
from app.retrieval.hybrid_retriever import HybridRetriever


def test_language_detection():
    assert detect_language("Show me a 2BR in JVC") == "en"
    assert detect_language("أريد شقة في دبي مارينا") == "ar"


def test_intent_classification():
    assert classify_intent("Find me a 2BR apartment in JVC under 1.5 million") == "property_search"
    assert classify_intent("What's the maximum mortgage LTV for expats?") == "mortgage_calculation"
    assert classify_intent("Am I eligible for a Golden Visa?") == "golden_visa"
    assert classify_intent("How does Ejari registration work?") == "legal_question"


def test_budget_extraction():
    assert extract_budget("I have a budget of 2 million AED") == 2_000_000
    assert extract_budget("looking for something under 750k") == 750_000
    assert extract_budget("AED 1500000 max") == 1_500_000


def test_bedroom_extraction():
    assert extract_bedrooms("looking for a 2 bedroom apartment") == 2
    assert extract_bedrooms("a studio would work") == 0


def test_property_search_budget_filter():
    agent = PropertySearchAgent()
    results = agent.search(max_budget_aed=1_000_000, min_bedrooms=1, area="JVC")
    assert all(r["price_aed"] <= 1_000_000 for r in results)
    assert all(r["bedrooms"] >= 1 for r in results)
    assert all("jumeirah village circle" in r["area"].lower() for r in results)


def test_property_search_area_stats():
    agent = PropertySearchAgent()
    stats = agent.area_stats("Business Bay")
    assert stats is not None
    assert stats["listings_count"] > 0


def test_mortgage_ltv_first_property_under_5m():
    result = compute_mortgage_eligibility(
        property_price_aed=2_000_000, monthly_income_aed=40_000, is_first_property=True, is_off_plan=False
    )
    assert result["max_ltv_pct"] == 80.0
    assert result["max_loan_aed"] == 1_600_000
    assert result["min_down_payment_aed"] == 400_000


def test_mortgage_ltv_offplan():
    result = compute_mortgage_eligibility(
        property_price_aed=1_000_000, monthly_income_aed=30_000, is_off_plan=True
    )
    assert result["max_ltv_pct"] == 50.0


def test_mortgage_ltv_second_property():
    result = compute_mortgage_eligibility(
        property_price_aed=3_000_000, monthly_income_aed=50_000, is_first_property=False
    )
    assert result["max_ltv_pct"] == 65.0


def test_golden_visa_eligible():
    result = compute_golden_visa_eligibility(property_value_aed=2_500_000, outstanding_mortgage_aed=0)
    assert result["eligible"] is True


def test_golden_visa_not_eligible_due_to_mortgage():
    result = compute_golden_visa_eligibility(property_value_aed=2_500_000, outstanding_mortgage_aed=1_000_000)
    # paid equity = 1,500,000 < 2,000,000 threshold
    assert result["eligible"] is False
    assert result["shortfall_aed"] == 500_000


def test_transaction_costs():
    result = compute_transaction_costs(property_price_aed=1_000_000, mortgage_amount_aed=800_000)
    assert result["dld_transfer_fee_aed"] == 40_000
    assert result["mortgage_registration_fee_aed"] == 2_000


def test_rental_yield():
    result = compute_rental_yield(property_price_aed=1_000_000, annual_rent_aed=70_000, annual_service_charge_aed=10_000)
    assert result["gross_yield_pct"] == 7.0
    assert result["net_yield_pct"] == 6.0


def test_hybrid_retrieval_golden_visa():
    retriever = HybridRetriever()
    results = retriever.search("golden visa property investment threshold", top_k=3, language_filter="en")
    assert len(results) > 0
    assert any(r["doc_id"] == "RE-GOLDEN-VISA" for r in results)


def test_hybrid_retrieval_arabic_ejari():
    retriever = HybridRetriever()
    results = retriever.search("تسجيل عقد الإيجار", top_k=3, language_filter="ar")
    assert len(results) > 0
    assert results[0]["language"] == "ar"
