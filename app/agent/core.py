"""
Agent: understand -> plan -> act -> verify -> respond, with session memory.

    agent = Agent()
    reply = agent.handle("I earn 45,000 a month and have 600k saved", session)
"""
import hashlib
import json
import time
from typing import Callable, Dict, List, Optional

from app.agent import composer, planner, verifier
from app.agent import tools as T
from app.agent.lexicon import get_lexicon
from app.agent.memory import PROFILE_KEYS, Session
from app.agent.nlu import parse
from app.config import LISTINGS_PATH

SLOT_FILLED = {
    "income": lambda e: e.get("income") is not None,
    "price": lambda e: e.get("price") is not None or e.get("budget") is not None or e.get("refs_present"),
    "rent": lambda e: e.get("rent_annual") is not None,
    "search_filters": lambda e: any(e.get(k) is not None for k in ("area", "budget", "bedrooms", "type", "status")) or bool(e.get("unknown_place")),
    "compare_refs": lambda e: bool(e.get("refs_present")),
    "shortlist_ref": lambda e: bool(e.get("refs_present")),
    "whatif_base": lambda e: any(e.get(k) is not None for k in ("income", "price")),
    "contact": lambda e: any(e.get(k) for k in ("contact_email", "contact_phone", "contact_name")),
}


class Agent:
    def __init__(self, listings: Optional[List[Dict]] = None, retriever=None, lex=None,
                 lead_sink: Optional[Callable[[Dict], None]] = None):
        if listings is None:
            listings = json.loads(open(LISTINGS_PATH, encoding="utf-8").read())
        if retriever is None:
            from app.retrieval.hybrid_retriever import HybridRetriever
            retriever = HybridRetriever()
        self.lex = lex or get_lexicon()
        self.C = self.lex.constants
        self.cat = T.Catalog(listings)
        self.retriever = retriever
        self.lead_sink = lead_sink

    # ------------------------------------------------------------------ main loop
    def handle(self, text: str, session: Session, language: str = "auto") -> Dict:
        t0 = time.time()
        lex = self.lex
        session.turn_count += 1
        pending = session.pending
        nlu = parse(text, lex, language, pending["slot"] if pending else None)
        lang = nlu.language
        trace = [{"agent": "Understand", "action": "parse",
                  "detail": "language=%s, goals=%s" % (lang, ",".join(nlu.goals) or "none"), "ms": 0}]

        if "reset" in nlu.goals:
            session.reset()
            return self._simple(session, lang, "reset_done", trace, t0)

        ent = nlu.entities
        goals = list(nlu.goals)
        if "afford" in goals and "mortgage" not in goals and (ent.get("price") is not None or nlu.refs):
            goals = ["mortgage" if g == "afford" else g for g in goals]  # "can I afford THIS flat" is a check on that price
        resumed = False
        if pending:
            filled = SLOT_FILLED.get(pending["slot"], lambda e: False)(ent)
            own = [g for g in goals if g not in ("greeting", "help")]
            compatible = set(own) <= set(pending["goals"]) | {"afford", "mortgage", "search"}
            if filled and compatible:
                goals = list(dict.fromkeys(pending["goals"] + own))
                resumed = True
            elif not (set(goals) - {"greeting", "help"}) and pending.get("tries", 0) < 1:
                goals = list(pending["goals"])
                pending["tries"] = pending.get("tries", 0) + 1
                resumed = True
            session.pending = None if not (resumed and not filled) else pending
        if resumed:
            trace.append({"agent": "Memory", "action": "resume", "detail": "continuing %s" % ",".join(goals), "ms": 0})

        actionable = set(goals) - {"greeting", "help"}
        if not actionable and any(ent.get(k) for k in ("contact_email", "contact_phone")) and (session.shortlist or session.focus_id):
            goals, actionable = ["handoff"], {"handoff"}
        if not actionable and ent.get("rent_annual") is not None and (ent.get("price") is not None or session.focus_id or session.profile.get("price")):
            goals, actionable = ["yield"], {"yield"}
        facts = ("income", "cash", "debt", "rate", "tenor", "down_pct")
        if not actionable and any(ent.get(k) is not None for k in facts):
            goals, actionable = ["afford"], {"afford"}  # the user just gave us numbers: put them to work
        if not actionable:
            key = "help" if "help" in goals else ("hello" if "greeting" in goals else "fallback")
            self._merge(session, nlu)
            return self._simple(session, lang, key, trace, t0)

        self._merge(session, nlu)
        ref_ids = planner.resolve_refs(nlu.refs, session, self.cat)
        plan = planner.make_plan(self, nlu, session, sorted(set(goals), key=goals.index), ref_ids)
        trace.append({"agent": "Planner", "action": "plan",
                      "detail": " -> ".join(s["tool"] for s in plan["steps"]) + ("; asks: %s" % plan["asks"][0]["slot"] if plan["asks"] else ""),
                      "ms": 0})
        ex = planner.execute(self, nlu, session, plan)
        trace += ex["trace"]
        R = ex["results"]

        # --- state updates
        if "search" in R and R["search"].get("items"):
            session.last_results = [i["id"] for i in R["search"]["items"]]
            session.focus_id = session.last_results[0] if len(session.last_results) == 1 else session.focus_id
            session.searched = True
        if ref_ids and len(ref_ids) == 1 and not (set(goals) & {"compare"}):
            session.focus_id = ref_ids[0]

        # --- hand-off packet (needs contact)
        lead = None
        if "handoff" in R:
            qualified = bool(session.contact.get("phone") or session.contact.get("email"))
            R["handoff"] = {"packet": T.build_handoff(session, self.cat, qualified, "")}
            if qualified:
                key = hashlib.sha1(json.dumps([session.contact, session.shortlist, session.focus_id], sort_keys=True).encode()).hexdigest()[:10]
                if key not in session.lead_ids:
                    session.lead_ids.append(key)
                    lead = dict(R["handoff"]["packet"], lead_id=key, session_id=session.id, ts=int(time.time()))
                    if self.lead_sink:
                        try:
                            self.lead_sink(lead)
                        except Exception as exc:  # never fail the user's turn over a sink problem
                            trace.append({"agent": "Tool", "action": "lead_sink", "detail": "failed: %s" % exc, "ms": 0})
            else:
                plan["asks"] = [{"slot": "contact", "goals": ["handoff"]}]

        # --- respond
        composed = composer.compose(self, nlu, session, plan, ex, lang)
        final = composed["text"]
        if composed["disclaimer"]:
            final = final + "\n" + composed["disclaimer_text"]
        ver = verifier.verify(self, nlu, session, plan, ex, composed, final, lang)
        trace.append({"agent": "Verifier", "action": "self_check",
                      "detail": "%d/%d checks passed" % (sum(c["ok"] for c in ver["checks"]), len(ver["checks"])), "ms": 0})
        if not ver["verified"]:
            final = lex.t(lang, "verify_failed") + "\n" + final

        ask = composed["ask"] or (plan["asks"][0] if plan["asks"] else None)
        if ask:
            session.pending = {"goals": ask["goals"], "slot": ask["slot"], "tries": 0}
        else:
            session.pending = None
        sugg = composer.suggest(self, session, [s["tool"] for s in plan["steps"] if s["status"] == "ok"], R, lang, ask, nlu)
        trace.append({"agent": "Respond", "action": "compose", "detail": "%d block(s)" % len(composed["blocks"]),
                      "ms": round((time.time() - t0) * 1000, 2)})
        return self._reply(session, lang, final, goals, plan, composed["blocks"], sugg, ask, ver, trace, lead)

    # ------------------------------------------------------------------ helpers
    def _merge(self, session: Session, nlu) -> None:
        ent = nlu.entities
        if ent.get("area") and session.profile.get("area") and ent["area"] != session.profile["area"]:
            for k in ("bedrooms", "bedrooms_op", "type", "status"):  # a different area is a fresh search: don't carry old unit filters
                session.profile.pop(k, None)
        for k in PROFILE_KEYS:
            if ent.get(k) is not None:
                session.profile[k] = ent[k]
        if ent.get("bedrooms") is not None:
            session.profile["bedrooms_op"] = ent.get("bedrooms_op", "exact")
        for k, name in (("contact_name", "name"), ("contact_phone", "phone"), ("contact_email", "email")):
            if ent.get(k):
                session.contact[name] = ent[k]

    def _simple(self, session, lang, key, trace, t0):
        text = self.lex.t(lang, key)
        sugg = composer.suggest(self, session, [], {}, lang, None, None) if key != "reset_done" else \
            composer.suggest(self, session, [], {}, lang, None, None)
        trace.append({"agent": "Respond", "action": key, "detail": "", "ms": round((time.time() - t0) * 1000, 2)})
        return self._reply(session, lang, text, [], {"steps": [], "assumptions": [], "asks": []}, [], sugg, None,
                           {"checks": [], "verified": True}, trace, None)

    def _reply(self, session, lang, text, goals, plan, blocks, sugg, ask, ver, trace, lead):
        return {
            "answer": text, "language": lang, "session_id": session.id, "goals": goals,
            "plan": [{"tool": s["tool"], "status": s["status"], "detail": s["detail"]} for s in plan["steps"]],
            "assumptions": plan["assumptions"], "blocks": blocks, "suggestions": sugg,
            "ask": ask["slot"] if ask else None, "checks": ver["checks"], "verified": ver["verified"],
            "trace": trace, "profile": dict(session.profile), "shortlist": list(session.shortlist),
            "focus_id": session.focus_id, "lead": lead,
        }
