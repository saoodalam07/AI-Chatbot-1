"""
Verifier: the agent checks its own draft against the tool outputs before answering. Nothing here calls a model.
"""
import re
from typing import Dict, List

from app.agent import finance as F

CALC = {"afford", "mortgage", "fees", "visa", "yield", "whatif", "legal"}
NUM = re.compile(r"(^|[^A-Za-z0-9.,])(\d[\d,]*(?:\.\d+)?)(?![A-Za-z\d])")


def numbers_in(text: str) -> List[float]:
    out = []
    for m in NUM.finditer(text):
        raw = m.group(2).rstrip(",")
        try:
            out.append(float(raw.replace(",", "")))
        except ValueError:
            pass
    return out


def _flat(obj, out):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(abs(float(obj)))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in ("text", "title", "source"):
                _flat(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _flat(v, out)


def allowed_numbers(agent, nlu, session, plan, ex) -> List[float]:
    vals: List[float] = []
    _flat(ex["results"], vals)
    _flat(plan["assumptions"], vals)
    _flat(session.profile, vals)
    _flat(agent.C, vals)
    vals += [v * 100 for v in list(vals) if 0 < v < 1]          # 0.04 -> 4 (%)
    vals += numbers_in(nlu.text)
    for res in ex["results"].values():
        for c in (res.get("citations") or []) if isinstance(res, dict) else []:
            vals += numbers_in(c.get("text", "")) + numbers_in(c.get("title", "")) + numbers_in(c.get("source", ""))
    for lst in session.shortlist:
        vals.append(float(agent.cat.by_id[lst]["price_aed"]))
    return vals


def _close(v: float, allowed: List[float]) -> bool:
    tol = max(0.51, abs(v) * 0.005)
    return any(abs(v - a) <= tol for a in allowed)


def check_numbers(text: str, allowed: List[float]) -> Dict:
    bad = []
    for v in numbers_in(text):
        if (v <= 31 and float(v).is_integer()) or (1900 <= v <= 2100 and float(v).is_integer()):
            continue
        if not _close(v, allowed):
            bad.append(v)
    return {"id": "numbers_traceable", "ok": not bad, "detail": ("untraceable: %s" % bad) if bad else "every figure matches a tool output or your input"}


def verify(agent, nlu, session, plan, ex, composed, final_text: str, lang: str) -> Dict:
    R, C = ex["results"], agent.C
    ran = [s["tool"] for s in plan["steps"] if s["status"] == "ok"]
    checks: List[Dict] = []
    checks.append(check_numbers(final_text, allowed_numbers(agent, nlu, session, plan, ex)))

    if "legal" in ran:
        cites = R["legal"]["citations"]
        ok = bool(cites) or agent.lex.t(lang, "law_none") in final_text
        checks.append({"id": "citations_for_legal", "ok": ok,
                       "detail": "%d cited section(s)" % len(cites) if cites else "no matching section; said so instead of guessing"})

    if "search" in ran and not R["search"].get("unknown_place"):
        s = R["search"]
        eff, crit, bad = s["effective"], s["criteria"], []
        cap = s.get("capped_by_affordability")
        budget = eff["budget"]
        if cap and (budget is None or cap["ceiling"] < budget):
            budget = cap["ceiling"]
        cat = agent.cat.by_id
        for it in s["items"]:
            l = cat[it["id"]]
            if budget is not None and l["price_aed"] > budget:
                bad.append(it["id"] + ":budget")
            if crit.get("area") and l["area"] != crit["area"]:
                bad.append(it["id"] + ":area")
            if crit.get("bedrooms") is not None:
                if (eff["bedrooms_op"] == "exact" and l["bedrooms"] != crit["bedrooms"]) or \
                   (eff["bedrooms_op"] == "min" and l["bedrooms"] < crit["bedrooms"]):
                    bad.append(it["id"] + ":beds")
            if eff.get("type") and l["type"] != eff["type"]:
                bad.append(it["id"] + ":type")
            if eff.get("status") and l["status"] != eff["status"]:
                bad.append(it["id"] + ":status")
        checks.append({"id": "constraints_respected", "ok": not bad,
                       "detail": ("violations: %s" % bad) if bad else "all %d result(s) satisfy the filters shown" % len(s["items"])})

    bad = []
    if "mortgage" in ran:
        r = R["mortgage"]
        if r["loan_aed"] > r["max_loan_ltv_aed"] + 1 or r["income_ok"] != (r["max_loan_ltv_aed"] <= r["max_loan_dbr_aed"]):
            bad.append("mortgage")
        if F.pmt(r["loan_aed"], r["rate_pct"], r["tenor_years"]) > r["dbr_monthly_cap_aed"] + 1:
            bad.append("instalment_over_cap")
        if "cash_aed" in r and r["cash_ok"] != (r["cash_aed"] >= r["upfront_cash_aed"]):
            bad.append("cash_verdict")
    if "afford" in ran and "error" not in R["afford"]:
        r = R["afford"]
        if F.pmt(r["max_loan_dbr_aed"], r["rate_pct"], r["tenor_years"]) > r["dbr_monthly_cap_aed"] + 1:
            bad.append("afford_cap")
        if "max_price_aed" in r and r["upfront_at_max_aed"] > r["cash_aed"] + 1:
            bad.append("afford_cash")
    if "visa" in ran:
        r = R["visa"]
        if r["eligible"] != (r["paid_equity_aed"] >= r["threshold_aed"]):
            bad.append("visa")
    if "fees" in ran:
        r = R["fees"]
        if abs(r["total_aed"] - (r["dld_fee_aed"] + r["admin_fee_aed"] + r["mortgage_registration_aed"])) > 1:
            bad.append("fees_total")
    if set(ran) & {"mortgage", "afford", "visa", "fees"}:
        checks.append({"id": "verdicts_consistent", "ok": not bad,
                       "detail": ("inconsistent: %s" % bad) if bad else "verdicts re-derived from the inputs match"})

    for s in plan["steps"]:
        if s["tool"] in ("afford", "mortgage") and s["status"] == "ok":
            ok = s["args"]["income"] == session.profile.get("income")
            checks.append({"id": "no_invented_inputs", "ok": ok,
                           "detail": "income came from you" if ok else "income not supplied by user"})
            break

    if set(ran) & CALC:
        dis = agent.lex.t(lang, "disclaimer")
        checks.append({"id": "disclaimer_present", "ok": dis in final_text, "detail": "indicative-only notice included"})

    return {"checks": checks, "verified": all(c["ok"] for c in checks)}
