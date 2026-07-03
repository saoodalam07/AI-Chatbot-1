"""
Calculation agent — same philosophy as the tax project's CalculationAgent:
anything with a real financial or legal consequence (loan eligibility,
visa threshold, transaction costs) is computed in plain Python, never left
to the LLM to estimate.
"""
from typing import Optional

from app.config import (
    DBR_MAX,
    DLD_TRANSFER_FEE_RATE,
    GOLDEN_VISA_THRESHOLD_AED,
    LTV_EXPAT_FIRST_OVER_5M,
    LTV_EXPAT_FIRST_UNDER_5M,
    LTV_EXPAT_SECOND_PLUS,
    LTV_OFFPLAN,
)


def compute_mortgage_eligibility(
    property_price_aed: float,
    monthly_income_aed: float,
    existing_monthly_debt_aed: float = 0,
    is_first_property: bool = True,
    is_off_plan: bool = False,
) -> dict:
    if is_off_plan:
        max_ltv = LTV_OFFPLAN
        ltv_note = "Off-plan purchases are typically capped at a lower LTV (50%), reflecting construction risk."
    elif not is_first_property:
        max_ltv = LTV_EXPAT_SECOND_PLUS
        ltv_note = "Second-or-subsequent property caps LTV at 65% regardless of price, for expatriates."
    elif property_price_aed <= 5_000_000:
        max_ltv = LTV_EXPAT_FIRST_UNDER_5M
        ltv_note = "First property at or below AED 5,000,000: expatriate LTV cap is 80%."
    else:
        max_ltv = LTV_EXPAT_FIRST_OVER_5M
        ltv_note = "First property above AED 5,000,000: expatriate LTV cap is 70%."

    max_loan_by_ltv = property_price_aed * max_ltv
    min_down_payment = property_price_aed - max_loan_by_ltv

    # Rough affordability check via DBR: assume a representative mortgage
    # rate/tenor to translate the LTV-capped loan into an indicative monthly
    # instalment, purely to flag whether DBR is likely to bind before LTV does.
    assumed_annual_rate = 0.045
    tenor_years = 25
    monthly_rate = assumed_annual_rate / 12
    n_payments = tenor_years * 12
    if monthly_rate > 0:
        indicative_instalment = max_loan_by_ltv * (
            monthly_rate * (1 + monthly_rate) ** n_payments
        ) / ((1 + monthly_rate) ** n_payments - 1)
    else:
        indicative_instalment = max_loan_by_ltv / n_payments

    dbr_capacity = monthly_income_aed * DBR_MAX - existing_monthly_debt_aed
    dbr_binding = indicative_instalment > dbr_capacity

    return {
        "property_price_aed": property_price_aed,
        "max_ltv_pct": round(max_ltv * 100, 1),
        "max_loan_aed": round(max_loan_by_ltv, 0),
        "min_down_payment_aed": round(min_down_payment, 0),
        "ltv_note": ltv_note,
        "indicative_monthly_instalment_aed": round(indicative_instalment, 0),
        "dbr_monthly_capacity_aed": round(max(dbr_capacity, 0), 0),
        "dbr_likely_binding_constraint": dbr_binding,
        "assumptions": f"Indicative instalment assumes {assumed_annual_rate*100:.1f}% annual rate over {tenor_years} years — for orientation only, not a bank quote.",
    }


def compute_golden_visa_eligibility(
    property_value_aed: float, outstanding_mortgage_aed: float = 0
) -> dict:
    equity_aed = property_value_aed - outstanding_mortgage_aed
    eligible = equity_aed >= GOLDEN_VISA_THRESHOLD_AED
    shortfall = max(GOLDEN_VISA_THRESHOLD_AED - equity_aed, 0)
    return {
        "property_value_aed": property_value_aed,
        "outstanding_mortgage_aed": outstanding_mortgage_aed,
        "paid_equity_aed": equity_aed,
        "threshold_aed": GOLDEN_VISA_THRESHOLD_AED,
        "eligible": eligible,
        "shortfall_aed": shortfall,
        "note": (
            "Equity meets the AED 2,000,000 Golden Visa property threshold."
            if eligible
            else f"Paid-up equity is AED {shortfall:,.0f} short of the AED 2,000,000 threshold — "
            "paying down the mortgage further or choosing a higher-value property would close the gap."
        ),
    }


def compute_transaction_costs(property_price_aed: float, mortgage_amount_aed: float = 0) -> dict:
    dld_fee = property_price_aed * DLD_TRANSFER_FEE_RATE
    dld_admin_fee = 430
    mortgage_reg_fee = mortgage_amount_aed * 0.0025 if mortgage_amount_aed else 0
    total = dld_fee + dld_admin_fee + mortgage_reg_fee
    return {
        "dld_transfer_fee_aed": round(dld_fee, 0),
        "dld_admin_fee_aed": dld_admin_fee,
        "mortgage_registration_fee_aed": round(mortgage_reg_fee, 0),
        "estimated_total_transaction_cost_aed": round(total, 0),
        "note": "DLD transfer fee (4%) is often paid fully by the buyer in current market practice, though it's technically negotiable between parties.",
    }


def compute_rental_yield(property_price_aed: float, annual_rent_aed: float, annual_service_charge_aed: float = 0) -> dict:
    gross_yield = (annual_rent_aed / property_price_aed) * 100
    net_yield = ((annual_rent_aed - annual_service_charge_aed) / property_price_aed) * 100
    return {
        "gross_yield_pct": round(gross_yield, 2),
        "net_yield_pct": round(net_yield, 2),
        "annual_rent_aed": annual_rent_aed,
        "annual_service_charge_aed": annual_service_charge_aed,
    }


class CalculationAgent:
    def compute(self, request) -> Optional[dict]:
        out = {}
        if request.property_price_aed and request.monthly_income_aed:
            out["mortgage"] = compute_mortgage_eligibility(
                property_price_aed=request.property_price_aed,
                monthly_income_aed=request.monthly_income_aed,
                existing_monthly_debt_aed=request.existing_monthly_debt_aed or 0,
                is_first_property=request.is_first_property if request.is_first_property is not None else True,
                is_off_plan=request.is_off_plan or False,
            )
        if request.property_price_aed and request.check_golden_visa:
            out["golden_visa"] = compute_golden_visa_eligibility(
                property_value_aed=request.property_price_aed,
                outstanding_mortgage_aed=request.outstanding_mortgage_aed or 0,
            )
        if request.property_price_aed and request.check_transaction_costs:
            out["transaction_costs"] = compute_transaction_costs(
                property_price_aed=request.property_price_aed,
                mortgage_amount_aed=request.mortgage_amount_aed or 0,
            )
        if request.property_price_aed and request.annual_rent_aed:
            out["rental_yield"] = compute_rental_yield(
                property_price_aed=request.property_price_aed,
                annual_rent_aed=request.annual_rent_aed,
                annual_service_charge_aed=request.annual_service_charge_aed or 0,
            )
        return out or None
