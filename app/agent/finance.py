"""
Deterministic money maths for the agent. Nothing here is ever left to a language model.

All amounts are plain AED numbers; results are rounded half-up so the JavaScript twin gives the same digits.
Rules mirror the project's legal corpus (app/data/re_law_sections.json): Central Bank LTV caps, 50% DBR,
DLD 4% + admin + 0.25% mortgage registration, Golden Visa AED 2,000,000 paid-up property equity.
"""
from typing import Dict, Optional

from app.agent.text import rhu


def pmt(loan: float, rate_pct: float, years: float) -> float:
    r = rate_pct / 100 / 12
    n = years * 12
    if loan <= 0:
        return 0.0
    if r == 0:
        return loan / n
    g = (1 + r) ** n
    return loan * r * g / (g - 1)


def loan_for_payment(payment: float, rate_pct: float, years: float) -> float:
    """Largest loan whose monthly instalment does not exceed `payment`."""
    r = rate_pct / 100 / 12
    n = years * 12
    if payment <= 0:
        return 0.0
    if r == 0:
        return payment * n
    g = (1 + r) ** n
    return payment * (g - 1) / (r * g)


def ltv_for(price: float, first: bool, offplan: bool, C: Dict) -> float:
    if offplan:
        return C["ltv_offplan"]
    if not first:
        return C["ltv_second_plus"]
    return C["ltv_first_under_5m"] if price <= C["ltv_price_tier_aed"] else C["ltv_first_over_5m"]


def ltv_kind(first: bool, offplan: bool) -> str:
    return "offplan" if offplan else ("second" if not first else "first")


def fees(price: float, loan: float, C: Dict) -> Dict:
    dld = price * C["dld_fee_rate"]
    admin = C["dld_admin_fee_aed"]
    reg = loan * C["mortgage_reg_rate"] if loan else 0
    return {
        "dld_fee_aed": rhu(dld),
        "admin_fee_aed": admin,
        "mortgage_registration_aed": rhu(reg),
        "total_aed": rhu(dld) + admin + rhu(reg),
        "dld_rate_pct": rhu(C["dld_fee_rate"] * 100, 2),
        "mortgage_reg_rate_pct": rhu(C["mortgage_reg_rate"] * 100, 2),
    }


def transaction_costs(price: float, loan: float, C: Dict) -> Dict:
    out = fees(price, loan, C)
    out["price_aed"] = rhu(price)
    out["loan_aed"] = rhu(loan)
    out["financed"] = bool(loan)
    return out


def _upfront(price: float, loan: float, C: Dict) -> float:
    return (price - loan) + price * C["dld_fee_rate"] + C["dld_admin_fee_aed"] + loan * C["mortgage_reg_rate"]


def mortgage_check(price: float, income: float, C: Dict, debt: float = 0, cash: Optional[float] = None,
                   rate_pct: Optional[float] = None, tenor: Optional[float] = None, first: bool = True,
                   offplan: bool = False) -> Dict:
    rate_pct = C["default_rate_pct"] if rate_pct is None else rate_pct
    tenor = C["default_tenor_years"] if tenor is None else tenor
    ltv = ltv_for(price, first, offplan, C)
    loan_ltv = price * ltv
    cap = max(income * C["dbr_max"] - debt, 0)
    loan_dbr = loan_for_payment(cap, rate_pct, tenor)
    loan = min(loan_ltv, loan_dbr)
    inst_full = pmt(loan_ltv, rate_pct, tenor)
    inst = pmt(loan, rate_pct, tenor)
    dbr_used = (inst_full + debt) / income * 100 if income > 0 else 0
    income_ok = loan_ltv <= loan_dbr
    upfront = _upfront(price, loan, C)
    out = {
        "price_aed": rhu(price), "income_aed": rhu(income), "debt_aed": rhu(debt),
        "rate_pct": rhu(rate_pct, 2), "tenor_years": rhu(tenor, 1),
        "kind": ltv_kind(first, offplan), "ltv_pct": rhu(ltv * 100, 1),
        "max_loan_ltv_aed": rhu(loan_ltv), "dbr_monthly_cap_aed": rhu(cap), "max_loan_dbr_aed": rhu(loan_dbr),
        "loan_aed": rhu(loan), "min_down_payment_aed": rhu(price - loan),
        "instalment_full_ltv_aed": rhu(inst_full), "instalment_aed": rhu(inst),
        "dbr_used_pct": rhu(dbr_used, 1), "dbr_limit_pct": rhu(C["dbr_max"] * 100, 1),
        "income_ok": income_ok, "extra_down_payment_aed": rhu(max(loan_ltv - loan_dbr, 0)),
        "upfront_cash_aed": rhu(upfront),
    }
    out.update({"fees_" + k: v for k, v in fees(price, loan, C).items() if k in ("dld_fee_aed", "admin_fee_aed", "mortgage_registration_aed", "total_aed")})
    if cash is not None:
        out["cash_aed"] = rhu(cash)
        out["cash_ok"] = cash >= upfront
        out["cash_gap_aed"] = rhu(max(upfront - cash, 0))
    return out


def affordability(income: float, C: Dict, debt: float = 0, cash: Optional[float] = None, rate_pct: Optional[float] = None,
                  tenor: Optional[float] = None, first: bool = True, offplan: bool = False) -> Dict:
    rate_pct = C["default_rate_pct"] if rate_pct is None else rate_pct
    tenor = C["default_tenor_years"] if tenor is None else tenor
    cap = max(income * C["dbr_max"] - debt, 0)
    loan_max = loan_for_payment(cap, rate_pct, tenor)

    def ltv(p):
        return ltv_for(p, first, offplan, C)

    def loan_at(p):
        return min(p * ltv(p), loan_max)

    # highest price at which the full max-LTV loan still fits inside the income limit
    p1 = loan_max / ltv(0)
    if first and not offplan and p1 > C["ltv_price_tier_aed"]:
        price_full = loan_max / C["ltv_first_over_5m"]
    else:
        price_full = p1
    out = {
        "income_aed": rhu(income), "debt_aed": rhu(debt), "rate_pct": rhu(rate_pct, 2), "tenor_years": rhu(tenor, 1),
        "kind": ltv_kind(first, offplan), "dbr_monthly_cap_aed": rhu(cap), "max_loan_dbr_aed": rhu(loan_max),
        "dbr_limit_pct": rhu(C["dbr_max"] * 100, 1),
        "price_full_ltv_aed": int(price_full // 1000 * 1000),
        "ltv_pct_at_full": rhu(ltv(price_full) * 100, 1),
        "cash_needed_full_ltv_aed": rhu(_upfront(price_full, price_full * ltv(price_full), C)),
    }
    if cash is not None:
        lo, hi = 0.0, 100_000_000.0
        for _ in range(100):
            mid = (lo + hi) / 2
            if _upfront(mid, loan_at(mid), C) <= cash:
                lo = mid
            else:
                hi = mid
        p = lo
        loan = loan_at(p)
        out.update({
            "cash_aed": rhu(cash),
            "max_price_aed": int(p // 1000 * 1000),
            "ltv_pct_at_max": rhu(ltv(p) * 100, 1),
            "loan_at_max_aed": rhu(loan),
            "upfront_at_max_aed": rhu(_upfront(p, loan, C)),
            "limited_by": "income" if loan >= loan_max - 1 else "cash",
        })
    return out


def golden_visa(price: float, C: Dict, outstanding: float = 0, first: bool = True, offplan: bool = False) -> Dict:
    threshold = C["golden_visa_threshold_aed"]
    equity = price - outstanding
    loan_scn = price * ltv_for(price, first, offplan, C)
    equity_fin = price - loan_scn
    return {
        "price_aed": rhu(price), "threshold_aed": threshold, "outstanding_aed": rhu(outstanding),
        "paid_equity_aed": rhu(equity), "eligible": equity >= threshold,
        "shortfall_aed": rhu(max(threshold - equity, 0)),
        "financed_loan_aed": rhu(loan_scn), "financed_equity_aed": rhu(equity_fin),
        "financed_shortfall_aed": rhu(max(threshold - equity_fin, 0)),
        "eligible_if_financed": equity_fin >= threshold,
        "max_outstanding_aed": rhu(max(price - threshold, 0)),
        "meets_value_threshold": price >= threshold,
        "offplan": offplan,
    }


def rental_yield(price: float, rent_annual: float, service_annual: float = 0) -> Dict:
    return {
        "price_aed": rhu(price), "rent_annual_aed": rhu(rent_annual), "service_annual_aed": rhu(service_annual),
        "gross_yield_pct": rhu(rent_annual / price * 100, 2),
        "net_yield_pct": rhu((rent_annual - service_annual) / price * 100, 2),
    }


def ltv_rules(C: Dict) -> Dict:
    return {
        "first_under_aed": C["ltv_price_tier_aed"],
        "first_under_pct": rhu(C["ltv_first_under_5m"] * 100, 1),
        "first_over_pct": rhu(C["ltv_first_over_5m"] * 100, 1),
        "second_pct": rhu(C["ltv_second_plus"] * 100, 1),
        "offplan_pct": rhu(C["ltv_offplan"] * 100, 1),
        "dbr_pct": rhu(C["dbr_max"] * 100, 1),
    }
