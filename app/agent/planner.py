"""
Planner + executor.

make_plan() turns the *set* of goals into an ordered list of tool steps, decides what is missing, and — instead of
inventing numbers — asks for exactly the missing slot. execute() runs the steps, feeding one tool's output to the next
(afford -> search ceiling, mortgage -> fees loan), and records every call.
"""
import re
import time
from typing import Dict, List, Optional

from app.agent import finance as F
from app.agent import tools as T

ORDER = ["shortlist", "afford", "mortgage", "ltv_rules", "search", "compare", "fees", "visa", "yield", "whatif",
         "area", "legal", "handoff"]


def _step(tool: str, **args) -> Dict:
    return {"id": tool, "tool": tool, "args": args, "status": "pending", "detail": ""}


def resolve_refs(refs: List[Dict], session, cat) -> List[str]:
    ids: List[str] = []
    shown = session.last_results
    for r in refs:
        if "id" in r and r["id"] in cat.by_id:
            ids.append(r["id"])
        elif "ord" in r:
            n = r["ord"]
            if n == -1 and shown:
                ids.append(shown[-1])
            elif 1 <= n <= len(shown):
                ids.append(shown[n - 1])
        elif "multi" in r and shown:
            ids.extend(shown[: (r["multi"] or min(3, len(shown)))])
        elif r.get("focus") and session.focus_id:
            ids.append(session.focus_id)
    return list(dict.fromkeys(ids))


def make_plan(agent, nlu, session, goals: List[str], ref_ids: List[str]) -> Dict:
    prof = session.profile
    ent = nlu.entities
    cat = agent.cat
    C = agent.C
    steps: List[Dict] = []
    asks: List[Dict] = []
    assumptions: List[Dict] = []
    gset = set(goals)

    if "fees" in gset and "legal" in gset and ent.get("price") is None and not ref_ids and \
            not re.search(r"dld|transaction|closing|transfer|upfront|buy|purchase|costs", nlu.text):
        gset.discard("fees")  # "what is the fee for Ejari" is a question about a rule, not a purchase-cost calculation
        goals = [g for g in goals if g != "fees"]
    first_stated = prof.get("first_property") is not None
    first = prof.get("first_property", True)
    if not first_stated and gset & {"afford", "mortgage", "fees", "visa"}:
        assumptions.append({"key": "as_first"})
    if prof.get("nationality") == "uae_national" and gset & {"afford", "mortgage"}:
        assumptions.append({"key": "as_national"})

    # ---- price resolution (never invented: stated > listing in this message > focus > earlier stated > budget)
    price, price_src, price_listing = None, None, None
    if ent.get("price") is not None:
        price, price_src = ent["price"], "stated"
    elif ref_ids:
        price_listing = cat.by_id[ref_ids[0]]
        price, price_src = price_listing["price_aed"], "listing"
    elif session.focus_id:
        price_listing = cat.by_id[session.focus_id]
        price, price_src = price_listing["price_aed"], "listing"
    elif prof.get("price") is not None:
        price, price_src = prof["price"], "stated"
    elif prof.get("budget") is not None and gset & {"fees", "visa", "mortgage", "yield"}:
        price, price_src = prof["budget"], "budget"
    offplan = (price_listing["status"] == "off-plan") if price_listing else (prof.get("status") == "off-plan")

    def price_assumption():
        if price_src == "listing":
            assumptions.append({"key": "as_price_listing", "title": price_listing["title"], "price": price})
        elif price_src == "budget":
            assumptions.append({"key": "as_price_budget", "price": price})

    income = prof.get("income")
    debt = prof.get("debt") or 0
    cash = prof.get("cash")
    if cash is None and prof.get("down_pct") is not None and price is not None:
        cash = price * prof["down_pct"] / 100
        assumptions.append({"key": "as_down_pct", "pct": prof["down_pct"], "cash": cash})
    calc_args = dict(income=income, debt=debt, cash=cash, rate=prof.get("rate"), tenor=prof.get("tenor"),
                     first=first, offplan=offplan)

    # ---- shortlist
    if "shortlist" in gset:
        op = nlu.shortlist_op
        if op in ("add", "remove"):
            ids = ref_ids or ([session.focus_id] if session.focus_id else [])
            if not ids and len(session.last_results) == 1:
                ids = list(session.last_results)
            if ids:
                steps.append(_step("shortlist", op=op, ids=ids))
            else:
                asks.append({"slot": "shortlist_ref", "goals": ["shortlist"]})
        else:
            steps.append(_step("shortlist", op=op, ids=[]))

    # ---- affordability / mortgage
    if gset & {"afford", "mortgage"}:
        if income is None:
            if price is not None or "afford" in gset:
                asks.append({"slot": "income", "goals": [g for g in goals if g in ("afford", "mortgage")]})
            else:
                steps.append(_step("ltv_rules"))
        else:
            explicit_price = ent.get("price") is not None or bool(ref_ids)
            if price is not None and ("mortgage" in gset or explicit_price):
                steps.append(_step("mortgage", price=price, price_src=price_src, **calc_args))
                price_assumption()
            else:
                steps.append(_step("afford", **calc_args))
            assumptions.append({"key": "as_rate"})
            if offplan:
                assumptions.append({"key": "as_offplan"})

    # ---- search (may depend on affordability)
    if "search" in gset:
        have_filters = any(prof.get(k) is not None for k in ("area", "budget"))
        if ent.get("unknown_place") and ent.get("area") is None:
            steps.append(_step("search", unknown_place=ent["unknown_place"]))
        elif not have_filters:
            asks.append({"slot": "search_filters", "goals": ["search"]})
        else:
            steps.append(_step("search", budget=prof.get("budget"), area=prof.get("area"), bedrooms=prof.get("bedrooms"),
                               bedrooms_op=prof.get("bedrooms_op", "exact"), type=prof.get("type"),
                               status=prof.get("status"), cap_from_afford=any(s["tool"] == "afford" for s in steps)))

    # ---- compare
    if "compare" in gset:
        ids = ref_ids if len(ref_ids) >= 2 else (session.last_results[:3] if len(session.last_results) >= 2 else
                                                 (session.shortlist[:3] if len(session.shortlist) >= 2 else []))
        if len(ids) >= 2:
            if len(ref_ids) < 2:
                assumptions.append({"key": "as_compare_top"})
            steps.append(_step("compare", ids=ids[:3], income=income, debt=debt, first=first))
        else:
            asks.append({"slot": "compare_refs", "goals": ["compare"]})

    # ---- fees / visa / yield need a price
    if "fees" in gset:
        if price is None:
            asks.append({"slot": "price", "goals": [g for g in goals if g in ("fees", "visa", "yield")] or ["fees"]})
        else:
            steps.append(_step("fees", price=price, price_src=price_src, offplan=offplan, first=first))
            if not any(s["tool"] == "mortgage" for s in steps):
                price_assumption()
    if "visa" in gset:
        if price is None:
            asks.append({"slot": "price", "goals": [g for g in goals if g in ("fees", "visa", "yield")] or ["visa"]})
        else:
            steps.append(_step("visa", price=price, price_src=price_src, first=first, offplan=offplan))
            if not any(s["tool"] in ("mortgage", "fees") for s in steps):
                price_assumption()
            assumptions.append({"key": "as_visa_cash"})
    if "yield" in gset:
        rent = prof.get("rent_annual")
        if price is None:
            asks.append({"slot": "price", "goals": ["yield"]})
        elif rent is None and price_listing is None:
            asks.append({"slot": "rent", "goals": ["yield"]})
        else:
            steps.append(_step("yield", price=price, rent=rent, listing=(price_listing["id"] if price_listing else None)))

    # ---- what-if
    if "whatif" in gset:
        base = session.last_calc
        overrides = {k: ent[k] for k in ("rate", "tenor", "cash", "income", "debt", "price") if ent.get(k) is not None}
        if "down_pct" in ent and base and base["params"].get("price"):
            overrides["cash"] = base["params"]["price"] * ent["down_pct"] / 100
        if base is None:
            asks.append({"slot": "whatif_base", "goals": ["whatif"]})
        else:
            steps.append(_step("whatif", overrides=overrides))

    # ---- area insights
    if "area_info" in gset:
        for a in (ent.get("areas") or [ent.get("area")])[:3]:
            if a:
                steps.append(_step("area", area=a))

    # ---- law (cited). Calculator goals pull in the law section behind them as grounding.
    computed = any(s["tool"] in ("afford", "mortgage", "fees", "visa", "yield") for s in steps)
    if "legal" in gset or computed:
        hints = []
        for g in ("fees", "visa", "mortgage", "afford"):
            if g in gset and agent.lex.topic_docs.get(g) not in hints:
                hints.append(agent.lex.topic_docs[g])
        steps.append(_step("legal", query=nlu.text, hints=hints, language=nlu.language))

    # ---- hand-off
    if "handoff" in gset:
        have = session.shortlist or session.focus_id or (prof.get("area") and prof.get("budget"))
        if have:
            steps.append(_step("handoff"))
        else:
            asks.append({"slot": "search_filters", "goals": ["handoff"]})

    steps.sort(key=lambda s: ORDER.index(s["tool"]))
    dedup, seen = [], set()
    for s in steps:
        if s["id"] not in seen:
            seen.add(s["id"])
            dedup.append(s)
    # one question at a time: the first thing we are blocked on
    order = ["income", "price", "rent", "search_filters", "compare_refs", "shortlist_ref", "whatif_base", "contact"]
    asks.sort(key=lambda a: order.index(a["slot"]) if a["slot"] in order else 99)
    return {"steps": dedup, "asks": asks[:1], "assumptions": assumptions}


# ============================================================================ executor
def _flatten_nums(obj, out):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _flatten_nums(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _flatten_nums(v, out)


def execute(agent, nlu, session, plan: Dict) -> Dict:
    cat, C, lex = agent.cat, agent.C, agent.lex
    results: Dict[str, Dict] = {}
    trace: List[Dict] = []
    for step in plan["steps"]:
        a = step["args"]
        t0 = time.time()
        try:
            tool = step["tool"]
            if tool == "shortlist":
                res = _shortlist(session, cat, a["op"], a["ids"])
            elif tool == "afford":
                res = F.affordability(a["income"], C, debt=a["debt"], cash=a["cash"], rate_pct=a["rate"], tenor=a["tenor"],
                                      first=a["first"], offplan=a["offplan"])
                session.last_calc = {"kind": "afford", "params": {k: a[k] for k in ("income", "debt", "cash", "rate", "tenor", "first", "offplan")}}
            elif tool == "mortgage":
                res = F.mortgage_check(a["price"], a["income"], C, debt=a["debt"], cash=a["cash"], rate_pct=a["rate"],
                                       tenor=a["tenor"], first=a["first"], offplan=a["offplan"])
                res["price_src"] = a["price_src"]
                session.last_calc = {"kind": "mortgage", "params": {k: a[k] for k in ("price", "income", "debt", "cash", "rate", "tenor", "first", "offplan")}}
            elif tool == "ltv_rules":
                res = F.ltv_rules(C)
            elif tool == "search":
                res = _search(agent, a, results)
            elif tool == "compare":
                res = T.compare_listings(cat, a["ids"], C, income=a.get("income"), debt=a.get("debt") or 0, first=a.get("first", True))
            elif tool == "fees":
                loan = results["mortgage"]["loan_aed"] if "mortgage" in results else 0
                res = F.transaction_costs(a["price"], loan, C)
                ltv_loan = a["price"] * F.ltv_for(a["price"], a["first"], a["offplan"], C)
                res["reg_if_financed_aed"] = int(F.fees(a["price"], ltv_loan, C)["mortgage_registration_aed"])
                res["ltv_loan_aed"] = int(round(ltv_loan))
            elif tool == "visa":
                res = F.golden_visa(a["price"], C, first=a["first"], offplan=a["offplan"])
            elif tool == "yield":
                if a["rent"] is not None:
                    rent, svc, src = a["rent"], 0, "stated"
                else:
                    e = cat.enrich(cat.by_id[a["listing"]])
                    rent, svc, src = e["rent_annual_est_aed"], e["service_annual_aed"], "listing"
                res = F.rental_yield(a["price"], rent, svc)
                res["rent_src"] = src
            elif tool == "whatif":
                res = _whatif(agent, session, a["overrides"])
            elif tool == "area":
                res = cat.area_stats(a["area"]) or {"area": a["area"], "listings": 0}
            elif tool == "legal":
                res = T.retrieve_law(agent.retriever, C, lex.stopwords, a["query"], a["language"], a["hints"])
            elif tool == "handoff":
                res = {"packet": None}  # built after contact details are merged, in core
            else:
                raise ValueError("unknown tool " + tool)
            step["status"] = "ok"
            results[step["id"]] = res
        except Exception as exc:  # a failing tool must not take the whole turn down
            step["status"] = "failed"
            step["detail"] = "%s: %s" % (type(exc).__name__, exc)
            results[step["id"]] = {"error": step["detail"]}
        trace.append({"agent": "Tool", "action": step["tool"], "detail": _summarise(step, results[step["id"]]),
                      "ms": round((time.time() - t0) * 1000, 2)})
        if step["status"] == "ok":
            step["detail"] = trace[-1]["detail"]
    return {"results": results, "trace": trace}


def _summarise(step, res) -> str:
    t = step["tool"]
    if step["status"] == "failed":
        return res["error"]
    if t == "search":
        if res.get("unknown_place"):
            return "no coverage for %s" % res["unknown_place"]
        return "%d match(es)%s" % (res["total"], (", relaxed: " + ",".join(r["kind"] for r in res["relaxed"])) if res["relaxed"] else "")
    if t == "afford":
        return "loan capacity AED %s" % format(res["max_loan_dbr_aed"], ",")
    if t == "mortgage":
        return "loan AED %s, income_ok=%s" % (format(res["loan_aed"], ","), res["income_ok"])
    if t == "legal":
        return "%d cited section(s)" % len(res["citations"])
    if t == "compare":
        return "%d listings" % len(res["rows"])
    if t == "shortlist":
        return "%s -> %d saved" % (res["op"], res["size"])
    return "ok"


def _shortlist(session, cat, op, ids) -> Dict:
    added, removed = [], []
    if op == "add":
        for i in ids:
            if i not in session.shortlist:
                session.shortlist.append(i)
                added.append(i)
        if len(ids) == 1:
            session.focus_id = ids[0]
    elif op == "remove":
        for i in ids:
            if i in session.shortlist:
                session.shortlist.remove(i)
                removed.append(i)
    elif op == "clear":
        removed = list(session.shortlist)
        session.shortlist.clear()
    return {"op": op, "added": added, "removed": removed, "ids": ids, "size": len(session.shortlist),
            "items": [cat.enrich(cat.by_id[i]) for i in session.shortlist]}


def _search(agent, a, results) -> Dict:
    cat, C = agent.cat, agent.C
    if a.get("unknown_place"):
        return {"items": [], "total": 0, "relaxed": [], "alternatives": [], "unknown_place": a["unknown_place"],
                "areas": cat.areas, "criteria": {}}
    budget, capped = a["budget"], None
    if a.get("cap_from_afford") and "afford" in results and "error" not in results["afford"]:
        r = results["afford"]
        ceiling = r.get("max_price_aed", r["price_full_ltv_aed"])
        if budget is None or ceiling < budget:
            budget, capped = ceiling, {"ceiling": ceiling, "with_cash": "max_price_aed" in r}
    res = T.search_properties(cat, C, budget=budget, area=a["area"], bedrooms=a["bedrooms"],
                              bedrooms_op=a["bedrooms_op"], type_=a["type"], status=a["status"])
    res["capped_by_affordability"] = capped
    res["unknown_place"] = None
    return res


def _whatif(agent, session, overrides) -> Dict:
    C = agent.C
    base = session.last_calc
    p = dict(base["params"])
    new = dict(p)
    new.update(overrides)

    def run(pp):
        if base["kind"] == "afford":
            return F.affordability(pp["income"], C, debt=pp["debt"], cash=pp["cash"], rate_pct=pp["rate"], tenor=pp["tenor"],
                                   first=pp["first"], offplan=pp["offplan"])
        return F.mortgage_check(pp["price"], pp["income"], C, debt=pp["debt"], cash=pp["cash"], rate_pct=pp["rate"],
                                tenor=pp["tenor"], first=pp["first"], offplan=pp["offplan"])

    old_r, new_r = run(p), run(new)
    keys = (["max_loan_dbr_aed", "max_price_aed", "price_full_ltv_aed", "cash_needed_full_ltv_aed"] if base["kind"] == "afford"
            else ["loan_aed", "instalment_aed", "dbr_used_pct", "upfront_cash_aed", "min_down_payment_aed"])
    changes = []
    for k in keys:
        if k in old_r and k in new_r and old_r[k] != new_r[k]:
            changes.append({"key": k, "old": old_r[k], "new": new_r[k], "delta": new_r[k] - old_r[k]})
    session.last_calc = {"kind": base["kind"], "params": new}
    return {"kind": base["kind"], "overrides": overrides, "old": old_r, "new": new_r, "changes": changes}
