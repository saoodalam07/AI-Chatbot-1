from typing import List, Literal, Optional

from pydantic import BaseModel


class QueryRequest(BaseModel):
    query: str
    language: Optional[Literal["en", "ar", "auto"]] = "auto"
    turn_count: Optional[int] = 1

    # Property search slots (filled progressively across turns)
    max_budget_aed: Optional[float] = None
    min_bedrooms: Optional[int] = None
    area: Optional[str] = None
    property_type: Optional[str] = None
    status: Optional[str] = None  # "ready" | "off-plan"

    # Calculation inputs
    property_price_aed: Optional[float] = None
    monthly_income_aed: Optional[float] = None
    existing_monthly_debt_aed: Optional[float] = None
    is_first_property: Optional[bool] = None
    is_off_plan: Optional[bool] = None
    outstanding_mortgage_aed: Optional[float] = None
    mortgage_amount_aed: Optional[float] = None
    annual_rent_aed: Optional[float] = None
    annual_service_charge_aed: Optional[float] = None
    check_golden_visa: Optional[bool] = False
    check_transaction_costs: Optional[bool] = False


class QueryResponse(BaseModel):
    query: str
    detected_language: str
    intent: str
    answer: str
    calculation: Optional[dict] = None
    properties: List[dict] = []
    citations: List[dict] = []
    lead_signal: Optional[dict] = None
    agent_trace: List[dict] = []
    latency_ms: float
