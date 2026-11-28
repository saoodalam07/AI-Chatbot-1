"""
Composer: turns tool results into the reply — text, structured blocks (for UI cards) and next-step suggestions.
Every number in `text` comes from a tool result; the verifier re-checks that afterwards.
"""
from typing import Dict, List

from app.agent.text import aed, num, group_int, rhu

CALC_GOALS = {"afford", "mortgage", "fees", "visa", "yield", "legal", "whatif"}


def _a(n):  # integer AED without the prefix
    return group_int(rhu(n))


def compose(agent, nlu, session, plan: Dict, ex: Dict, lang: str) -> Dict:
    lex = agent.lex
    t = lambda k, **kw: lex.t(lang, k, **kw)
    R = ex["results"]
    lines: List[str] = []
    blocks: List[Dict] = []
    ran = [s["tool"] for s in plan["steps"] if s["status"] == "ok"]

    for s in plan["steps"]:
        if s["status"] == "failed":
            lines.append(t("fallback"))
    for tool in ran:
        res = R[tool]
        fn = globals().get("_w_" + tool)
        if fn:
            fn(t, lines, blocks, res, agent, session, plan, R, lang)

    # assumptions, stated plainly right after the numbers they affect
    notes = []
    prof = session.profile
    C = agent.C
    calc_ran = bool(set(ran) & {"afford", "mortgage", "fees", "visa", "yield"})
    for a in (plan["assumptions"] if calc_ran else []):
        k = a["key"]
        if k == "as_rate":
            notes.append(t(k, rate=num(prof.get("rate") if prof.get("rate") is not None else C["default_rate_pct"], 2),
                           tenor=num(prof.get("tenor") if prof.get("tenor") is not None else C["default_tenor_years"])))
        elif k == "as_price_listing":
            notes.append(t(k, title=a["title"], price=_a(a["price"])))
        elif k == "as_price_budget":
            notes.append(t(k, price=_a(a["price"])))
        elif k == "as_down_pct":
            notes.append(t(k, pct=num(a["pct"]), cash=_a(a["cash"])))
        else:
            notes.append(t(k))
    if notes:
        blocks.append({"type": "assumptions", "data": notes})
        lines.append(" ".join(notes))

    disclaimer = bool(set(ran) & (CALC_GOALS | {"afford"}))
    # a question, when something is missing
    ask = plan["asks"][0] if plan["asks"] else None
    if ask:
        lines.append(t("ask_" + ask["slot"]))
    text = "\n".join(l for l in lines if l)
    return {"text": text, "blocks": blocks, "disclaimer": disclaimer, "ask": ask,
            "disclaimer_text": t("disclaimer") if disclaimer else ""}


# ---------------------------------------------------------------- per-tool writers
def _w_shortlist(t, lines, blocks, r, agent, session, plan, R, lang):
    op = r["op"]
    if op == "add" and r["added"]:
        titles = ", ".join(agent.cat.by_id[i]["title"] for i in r["added"])
        lines.append(t("shortlist_added", titles=titles, size=r["size"]))
    elif op == "add":
        lines.append(t("shortlist_added", titles=", ".join(agent.cat.by_id[i]["title"] for i in r["ids"]), size=r["size"]))
    elif op == "remove":
        lines.append(t("shortlist_removed", size=r["size"]))
    elif op == "clear":
        lines.append(t("shortlist_cleared"))
    elif r["size"] == 0:
        lines.append(t("shortlist_empty"))
    else:
        lines.append(t("shortlist_show", size=r["size"]))
        for i, it in enumerate(r["items"], 1):
            lines.append("%d. %s, %s (%s, %dBR)" % (i, it["title"], aed(it["price_aed"]), it["area"], it["bedrooms"]))
    blocks.append({"type": "shortlist", "data": r})


def _w_afford(t, lines, blocks, r, agent, session, plan, R, lang):
    debt_part = t("afford_debt", debt=_a(r["debt_aed"])) if r["debt_aed"] else ""
    lines.append(t("afford_head", income=_a(r["income_aed"]), debt_part=debt_part, loan=_a(r["max_loan_dbr_aed"]),
                   dbr=num(r["dbr_limit_pct"]), rate=num(r["rate_pct"], 2), tenor=num(r["tenor_years"])))
    lines.append(t("afford_full", ltv=num(r["ltv_pct_at_full"]), kind=r["kind"], price=_a(r["price_full_ltv_aed"]),
                   cash_needed=_a(r["cash_needed_full_ltv_aed"])))
    if "max_price_aed" in r:
        lines.append(t("afford_cash", cash=_a(r["cash_aed"]), price=_a(r["max_price_aed"]),
                       limit=t("limit_" + r["limited_by"]), upfront=_a(r["upfront_at_max_aed"])))
    blocks.append({"type": "afford", "data": r})


def _w_mortgage(t, lines, blocks, r, agent, session, plan, R, lang):
    if r["income_ok"]:
        lines.append(t("mortgage_ok", price=_a(r["price_aed"]), loan=_a(r["loan_aed"]), ltv=num(r["ltv_pct"]),
                       inst=_a(r["instalment_aed"]), dbr=num(r["dbr_used_pct"]), dbrlim=num(r["dbr_limit_pct"])))
    else:
        lines.append(t("mortgage_no", price=_a(r["price_aed"]), ltv=num(r["ltv_pct"]), loan=_a(r["loan_aed"]),
                       extra=_a(r["extra_down_payment_aed"])))
    lines.append(t("mortgage_upfront", down=_a(r["min_down_payment_aed"]), upfront=_a(r["upfront_cash_aed"])))
    if "cash_aed" in r:
        lines.append(t("cash_ok", cash=_a(r["cash_aed"])) if r["cash_ok"] else t("cash_gap", gap=_a(r["cash_gap_aed"]), cash=_a(r["cash_aed"])))
    blocks.append({"type": "mortgage", "data": r})


def _w_ltv_rules(t, lines, blocks, r, agent, session, plan, R, lang):
    lines.append(t("ltv_rules", under=_a(r["first_under_aed"]), u=num(r["first_under_pct"]), o=num(r["first_over_pct"]),
                   s=num(r["second_pct"]), p=num(r["offplan_pct"]), dbr=num(r["dbr_pct"])))
    blocks.append({"type": "ltv_rules", "data": r})


def _w_search(t, lines, blocks, r, agent, session, plan, R, lang):
    if r.get("unknown_place"):
        lines.append(t("unknown_place", areas=", ".join(r["areas"]), place=r["unknown_place"].title()))
        blocks.append({"type": "notice", "data": {"unknown_place": r["unknown_place"], "areas": r["areas"]}})
        return
    cap = r.get("capped_by_affordability")
    if cap:
        lines.append(t("cap_afford_cash" if cap["with_cash"] else "cap_afford", ceiling=_a(cap["ceiling"])))
    for rel in r["relaxed"]:
        if rel["kind"] == "beds":
            lines.append(t("relaxed_beds", beds=rel["beds"]))
        elif rel["kind"] == "budget":
            lines.append(t("relaxed_budget", pct=rel["pct"], budget=_a(rel["budget"])))
        else:
            lines.append(t("relaxed_type"))
    if r["items"]:
        lines.append(t("found", total=r["total"], shown=len(r["items"])))
        for i, it in enumerate(r["items"], 1):
            lines.append("%d. %s, %s (%s, %dBR, %s sqft)" % (i, it["title"], aed(it["price_aed"]), it["area"], it["bedrooms"], _a(it["size_sqft"])))
    else:
        lines.append(t("no_results"))
        if r["alternatives"]:
            lines.append(t("closest"))
            for i, it in enumerate(r["alternatives"], 1):
                lines.append("%d. %s, %s (%s, %dBR)" % (i, it["title"], aed(it["price_aed"]), it["area"], it["bedrooms"]))
    blocks.append({"type": "properties", "data": {"items": r["items"], "alternatives": r["alternatives"], "total": r["total"],
                                                  "relaxed": r["relaxed"], "criteria": r["criteria"]}})


def _w_compare(t, lines, blocks, r, agent, session, plan, R, lang):
    cat = agent.cat.by_id
    b = r["best"]
    nm = lambda i: cat[i]["title"]
    lines.append(t("compare_head", n=len(r["rows"]), price=nm(b["price"]), ppsf=nm(b["price_per_sqft"]),
                   **{"yield": nm(b["net_yield"])}, cash=nm(b["min_cash"])))
    blocks.append({"type": "compare", "data": r})


def _w_fees(t, lines, blocks, r, agent, session, plan, R, lang):
    lines.append(t("fees_head", price=_a(r["price_aed"]), dld=_a(r["dld_fee_aed"]), admin=_a(r["admin_fee_aed"]),
                   reg=_a(r["mortgage_registration_aed"]), total=_a(r["total_aed"])))
    if not r["mortgage_registration_aed"]:
        lines.append(t("fees_reg_note", reg=_a(r["reg_if_financed_aed"]), loan=_a(r["ltv_loan_aed"])))
    blocks.append({"type": "fees", "data": r})


def _w_visa(t, lines, blocks, r, agent, session, plan, R, lang):
    if r["eligible"]:
        lines.append(t("visa_yes", price=_a(r["price_aed"]), threshold=_a(r["threshold_aed"]), equity=_a(r["paid_equity_aed"])))
    elif not r["meets_value_threshold"]:
        lines.append(t("visa_value_no", price=_a(r["price_aed"]), threshold=_a(r["threshold_aed"]), short=_a(r["shortfall_aed"])))
    else:
        lines.append(t("visa_equity_no", price=_a(r["price_aed"]), equity=_a(r["paid_equity_aed"])))
    if r["meets_value_threshold"]:
        verdict = t("visa_ok") if r["eligible_if_financed"] else t("visa_notok", short=_a(r["financed_shortfall_aed"]))
        lines.append(t("visa_financed", equity=_a(r["financed_equity_aed"]), verdict=verdict))
        lines.append(t("visa_max_out", out=_a(r["max_outstanding_aed"])))
    blocks.append({"type": "visa", "data": r})


def _w_yield(t, lines, blocks, r, agent, session, plan, R, lang):
    lines.append(t("yield_head", gross=num(r["gross_yield_pct"], 2), rent=_a(r["rent_annual_aed"]), price=_a(r["price_aed"]),
                   net=num(r["net_yield_pct"], 2)))
    blocks.append({"type": "yield", "data": r})


def _w_whatif(t, lines, blocks, r, agent, session, plan, R, lang):
    parts = []
    for k, v in r["overrides"].items():
        key = {"rate": "ov_rate", "tenor": "ov_tenor", "cash": "ov_cash", "income": "ov_income", "debt": "ov_debt", "price": "ov_price"}[k]
        parts.append(t(key, v=_a(v) if k in ("cash", "income", "debt", "price") else num(v, 2)))
    lines.append(t("whatif_head", what=", ".join(parts)))
    if not r["changes"]:
        lines.append(t("whatif_same"))
    for c in r["changes"]:
        sign = "+" if c["delta"] > 0 else "-"
        lines.append(t("whatif_line", label=t("lbl_" + c["key"]) if ("lbl_" + c["key"]) in agent.lex.i18n["en"] else c["key"],
                       old=_a(c["old"]), new=_a(c["new"]), delta=sign + _a(abs(c["delta"]))))
    blocks.append({"type": "whatif", "data": r})


def _w_area(t, lines, blocks, r, agent, session, plan, R, lang):
    if not r.get("listings"):
        lines.append(t("area_none", area=r["area"]))
        return
    lines.append(t("area_head", area=r["area"], n=r["listings"], ppsf=_a(r["avg_price_per_sqft_aed"]),
                   **{"yield": num(r["avg_yield_pct"], 2)}, lo=_a(r["min_price_aed"]), hi=_a(r["max_price_aed"])))
    blocks.append({"type": "area", "data": r})


def _w_legal(t, lines, blocks, r, agent, session, plan, R, lang):
    cites = r["citations"]
    if not cites:
        lines.append(t("law_none"))
        return
    lines.append(t("law_head") + " " + "; ".join("%s (%s)" % (c["title"], c["source"]) for c in cites))
    blocks.append({"type": "citations", "data": [
        {"id": c["id"], "doc_id": c["doc_id"], "title": c["title"], "source": c["source"], "text": c["text"],
         "relevance": c["relevance"], "routed": c["routed"]} for c in cites]})


def _w_handoff(t, lines, blocks, r, agent, session, plan, R, lang):
    pk = r["packet"]
    parts = []
    p = pk["profile"]
    for k in ("area", "budget", "bedrooms", "income", "cash"):
        if p.get(k) is not None:
            parts.append("%s %s" % (k, _a(p[k]) if isinstance(p[k], (int, float)) else p[k]))
    if pk["shortlist"]:
        parts.append("; ".join("%s (%s)" % (s["title"], aed(s["price_aed"])) for s in pk["shortlist"]))
    elif pk["focus"]:
        parts.append("%s (%s)" % (pk["focus"]["title"], aed(pk["focus"]["price_aed"])))
    lines.append(t("handoff_ready", parts=", ".join(parts) if parts else "-"))
    if pk["qualified"]:
        c = pk["contact"]
        lines.append(t("handoff_sent", contact=c.get("name") or c.get("phone") or c.get("email")))
    blocks.append({"type": "handoff", "data": pk})


def suggest(agent, session, ran, R, lang, ask, nlu) -> List[Dict]:
    """Next-step chips. Each carries the goal it should trigger, so tests can check they round-trip through the NLU."""
    lex = agent.lex
    t = lambda k, **kw: lex.t(lang, k, **kw)
    out: List[Dict] = []

    def add(key, goal, **kw):
        out.append({"label": t(key, **kw), "text": t(key, **kw), "goal": goal})

    if ask:
        ex = {"income": "ex_income", "price": "ex_price", "rent": "ex_rent", "search_filters": "ex_filters",
              "compare_refs": "ex_compare", "contact": "ex_contact"}.get(ask["slot"])
        if ex:
            out.append({"label": t(ex), "text": t(ex), "goal": None, "slot": ask["slot"]})
        return out
    prof = session.profile
    last = [r for r in ran if r not in ("shortlist", "legal")]
    if "search" in ran and R["search"].get("items"):
        items = R["search"]["items"]
        if len(items) >= 2:
            add("sg_compare", "compare")
        add("sg_save", "shortlist")
        add("sg_fees_first", "fees")
        add("sg_afford_first", "afford")
    elif "search" in ran:
        add("sg_search", "search", area="Dubai Marina")
        add("sg_afford", "afford")
    elif "afford" in ran and "error" not in R["afford"]:
        r = R["afford"]
        budget = r.get("max_price_aed", r["price_full_ltv_aed"])
        add("sg_search_budget", "search", budget=_a(budget))
        add("sg_whatif_rate", "whatif")
    elif "mortgage" in ran:
        add("sg_whatif_rate", "whatif")
        add("sg_whatif_cash", "whatif")
        if "visa" not in ran:
            add("sg_visa", "visa")
    elif "fees" in ran:
        if "visa" not in ran:
            add("sg_visa", "visa")
    elif "visa" in ran:
        add("sg_fees", "fees", price=_a(R["visa"]["price_aed"]))
    elif "whatif" in ran:
        add("sg_whatif_rate", "whatif")
    elif "compare" in ran:
        add("sg_save", "shortlist")
    elif not last:
        add("sg_search", "search", area="Dubai Marina")
        add("sg_afford", "afford")
        add("sg_fees", "fees", price=_a(1800000))
    if (session.shortlist or session.focus_id) and "handoff" not in ran:
        add("sg_handoff", "handoff")
    if session.shortlist and "shortlist" not in ran:
        add("sg_show_shortlist", "shortlist")
    seen, final = set(), []
    for s in out:
        if s["text"] not in seen:
            seen.add(s["text"])
            final.append(s)
    return final[:4]
