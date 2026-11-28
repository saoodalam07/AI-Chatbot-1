"""
Natural-language understanding for the agent: turns one user message into
  - GOALS  (a *set* — "find a flat in Marina, what are the fees and do I get a Golden Visa" is three goals, not one label)
  - ENTITIES (budget, income, debt, cash, price, rate, tenor, bedrooms, area, type, status, listing references, contact)

It is deterministic and rule-based on purpose: every decision can be traced and tested, and the browser twin
(docs/assets/agent.js) behaves identically because both read the same lexicon file.

The important rule the old router lacked: an amount is classified by the words around it (income / debt / cash /
price / budget / rent), never guessed from its size.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.agent.lexicon import Lexicon
from app.agent.text import detect_language, normalize

_EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}")
_PHONE = re.compile(r"(?:\+|00)\d[\d ()-]{8,16}\d|\b0\d{2}[ -]?\d{3}[ -]?\d{4}\b")
_NAME = re.compile(r"\b(?:my name is|my name's)\s+([a-z]+(?: [a-z]+)?)")
_FIRST = re.compile(r"\b(first (home|property|purchase|time buyer|time)|first-time)\b")
_SECOND = re.compile(
    r"\b(second (home|property)|another property|already own(ed)? (a |an )?(property|home|flat|apartment|villa)|own (a|another) (property|home|flat|apartment|villa))\b"
)
_NATIONAL = re.compile(r"\b(uae national|emirati|citizen)\b|مواطن|اماراتي")
_PID = re.compile(r"\bp(\d{3})\b")
_ORD_WORDS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "last": -1}
_ORD = re.compile(
    r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b(?: (?:one|ones|listing|option|property|flat|apartment|villa|unit|home|house|result))?"
)
_ORD_AR = re.compile(r"(الاول|الاولي|الثاني|الثانيه|الثالث|الثالثه)")
_ORD_AR_MAP = {"الاول": 1, "الاولي": 1, "الثاني": 2, "الثانيه": 2, "الثالث": 3, "الثالثه": 3}
_NUMREF = re.compile(r"(?:#|\bnumber |\bno\.? |\boption |\blisting |\bitem |\bresult )(\d)\b")
_MULTI_N = re.compile(r"\b(?:first|top) (two|2|three|3)\b")
_MULTI_ALL = re.compile(r"\b(both|all of them|all three|all 3|both of them|these two|those two|these three|these|those)\b")
_FOCUS = re.compile(r"\b(that one|this one|that property|this property|that listing|this listing|the same one|it)\b")
_BEDS = re.compile(r"\b(\d+|one|two|three|four|five|six)\s?(\+)?\s?-?\s?(?:bed|beds|bedroom|bedrooms|br|bhk|b/r)\b")
_BEDS_AR = re.compile(r"(\d+)\s?غرف|غرفتين|غرفه واحده")
_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|percent|pct|بالمئه)")
_YEARS = re.compile(r"(\d+)\s?(?:years?|yrs?|yr|سنه|سنوات|سنين)")
_MONEY = re.compile(r"(\d+(?:\.\d+)?)\s?(million|mil|mn|m|k|thousand|مليون|الف)?(?![a-z0-9])")
_DOWN_AFTER = re.compile(r"\s*(down ?payment|deposit)")
_YEAR_CTX = re.compile(r"(?:in|by|since|year|during|until|till|of) $")
_MIN_WORDS = re.compile(r"(?:at least|minimum|min|more than) $")
_SHORT_SHOW = re.compile(r"\b(show|view|see|open|display|list|what('s| is| do i have))\b.*\b(shortlist|saved|favou?rites?)\b|\bmy (shortlist|favou?rites?|saved)\b")
_SHORT_CLEAR = re.compile(r"\b(clear|empty|delete|wipe|remove all)\b.*\b(shortlist|saved|favou?rites?)\b")
_SHORT_REMOVE = re.compile(r"\b(remove|unsave|drop|delete)\b")
_PRICE_ROLES = ("income", "debt", "cash", "rent", "price", "budget")
_UNIT = {"million": 1_000_000, "mil": 1_000_000, "mn": 1_000_000, "m": 1_000_000, "مليون": 1_000_000,
         "k": 1_000, "thousand": 1_000, "الف": 1_000}


@dataclass
class NLU:
    language: str
    text: str
    goals: List[str]
    entities: Dict
    refs: List[Dict] = field(default_factory=list)
    shortlist_op: Optional[str] = None
    filters_present: bool = False


def _cut(s: str, start: int, end: int) -> str:
    return s[:start] + " " * (end - start) + s[end:]


def _find_alias(text: str, alias: str) -> int:
    """Index of alias in text, or -1. Latin aliases must not sit inside a longer word."""
    if re.search(r"[a-z]", alias):
        m = re.search(r"(^|[^a-z])" + re.escape(alias) + r"(?![a-z])", text)
        return -1 if not m else m.start() + len(m.group(1))
    return text.find(alias)


def _last_cue_distance(window: str, regex) -> Optional[int]:
    last = None
    for m in regex.finditer(window):
        last = m
    return None if last is None else len(window) - last.end()


def _role_for_amount(work: str, start: int, end: int, lex: Lexicon):
    """Decide what an amount is from the words around it. Returns (role | None, per_month, annual).

    A cue sitting right next to the amount ("600k saved", "1.2m flat", "5000 monthly debt") beats a cue that is
    merely somewhere earlier in the sentence ("I earn 45,000 a month and have ... "); otherwise the nearest wins.
    """
    before = work[max(0, start - 34):start]
    digits = list(re.finditer(r"\d", before))
    if digits:  # words before the previous amount describe THAT amount, not this one ("salary 60k, 100k debt")
        before = before[digits[-1].end():]
    after = work[end:end + 30]
    best, best_d = None, None
    for role in _PRICE_ROLES:
        d = _last_cue_distance(before, lex.cue_before[role])
        if d is not None and (best_d is None or d < best_d):
            best, best_d = role, d
    per_month = bool(lex.cue_after["per_month_after"].search(after))
    per_year = bool(lex.cue_after["per_year_after"].search(after))
    after_role = None
    for role, key in (("income", "income_after"), ("debt", "debt_after"), ("cash", "cash_after"),
                      ("budget", "budget_after"), ("price", "price_after")):
        if lex.cue_after[key].search(after):
            after_role = role
            break
    if after_role is not None and (best is None or best_d > 8):
        best = after_role
    if best is None and per_month:
        best = "income"
    annual = per_year or _last_cue_distance(before, lex.cue_before["annual_before"]) is not None
    return best, per_month, annual


def parse(text: str, lex: Lexicon, requested_language: str = "auto", expected_slot: Optional[str] = None) -> NLU:
    t = normalize(text)
    language = detect_language(text) if requested_language in (None, "auto") else requested_language
    ent: Dict = {}
    work = re.sub(r"\b(rental|rent|gross|net)\s+yield\b", "yield", t)

    # ---------------------------------------------------------------- raw goals (regex only)
    raw_goals = _regex_goals(t, lex)

    # ---------------------------------------------------------------- contact details (for the broker hand-off)
    m = _EMAIL.search(work)
    if m:
        ent["contact_email"] = m.group(0)
        work = _cut(work, m.start(), m.end())
    m = _PHONE.search(work)
    if m:
        ent["contact_phone"] = re.sub(r"[ ()-]", "", m.group(0))
        work = _cut(work, m.start(), m.end())
    m = _NAME.search(work)
    if m:
        ent["contact_name"] = " ".join(w.capitalize() for w in m.group(1).split(" "))
        work = _cut(work, m.start(), m.end())

    # ---------------------------------------------------------------- buyer-status flags (before listing references:
    # "first property" must not be read as "the first listing")
    m = _FIRST.search(work)
    if m:
        ent["first_property"] = True
        work = _cut(work, m.start(), m.end())
    m = _SECOND.search(work)
    if m:
        ent["first_property"] = False
        work = _cut(work, m.start(), m.end())
    if _NATIONAL.search(work):
        ent["nationality"] = "uae_national"

    # ---------------------------------------------------------------- references to listings already shown
    refs: List[Dict] = []
    for m in list(_PID.finditer(work)):
        refs.append({"id": "P" + m.group(1)})
    work = _PID.sub(lambda mm: " " * len(mm.group(0)), work)
    m = _MULTI_N.search(work)
    if m:
        refs.append({"multi": 2 if m.group(1) in ("two", "2") else 3})
        work = _cut(work, m.start(), m.end())
    m = _MULTI_ALL.search(work)
    if m:
        refs.append({"multi": 0})
        work = _cut(work, m.start(), m.end())
    for m in list(_NUMREF.finditer(work)):
        refs.append({"ord": int(m.group(1))})
    work = _NUMREF.sub(lambda mm: " " * len(mm.group(0)), work)
    for m in list(_ORD.finditer(work)):
        refs.append({"ord": _ORD_WORDS[m.group(1)]})
    work = _ORD.sub(lambda mm: " " * len(mm.group(0)), work)
    for m in list(_ORD_AR.finditer(work)):
        refs.append({"ord": _ORD_AR_MAP[m.group(1)]})
    if _FOCUS.search(work):
        refs.append({"focus": True})

    # ---------------------------------------------------------------- bedrooms
    if re.search(r"\bstudios?\b|استوديو", work):
        ent["bedrooms"], ent["bedrooms_op"] = 0, "exact"
    m = _BEDS.search(work)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _WORDNUM[m.group(1)]
        ent["bedrooms"] = n
        ent["bedrooms_op"] = "min" if (m.group(2) or _MIN_WORDS.search(work[max(0, m.start() - 12):m.start()])) else "exact"
        work = _cut(work, m.start(), m.end())
    else:
        m = _BEDS_AR.search(work)
        if m:
            ent["bedrooms"] = int(m.group(1)) if m.group(1) else (2 if "غرفتين" in m.group(0) else 1)
            ent["bedrooms_op"] = "exact"
            work = _cut(work, m.start(), m.end())

    # ---------------------------------------------------------------- area / type / status / unknown place
    areas_seen = []  # (position of the earliest alias hit, canonical area)
    for canon, aliases in lex.areas.items():
        hits = [i for i in (_find_alias(t, a) for a in aliases) if i >= 0]
        if hits:
            areas_seen.append((min(hits), canon))
    areas_seen.sort()
    if areas_seen:
        ent["area"] = areas_seen[0][1]
        ent["areas"] = [canon for _, canon in areas_seen]
    for place in lex.other_places:
        if _find_alias(t, place) >= 0:
            ent["unknown_place"] = place
            break
    first = None
    for typ, aliases in lex.types.items():
        for alias in aliases:
            idx = _find_alias(t, alias)
            if idx >= 0 and (first is None or idx < first[0]):
                first = (idx, typ)
    if first:
        ent["type"] = first[1]
    first = None
    for st, aliases in lex.statuses.items():
        for alias in aliases:
            idx = _find_alias(t, alias)
            if idx >= 0 and (first is None or idx < first[0]):
                first = (idx, st)
    if first:
        ent["status"] = first[1]

    calc_goals = {"mortgage", "afford", "whatif"} & set(raw_goals)

    # ---------------------------------------------------------------- percentages and years
    for m in list(_PCT.finditer(work)):
        before = work[max(0, m.start() - 30):m.start()]
        after_dp = _DOWN_AFTER.match(work[m.end():m.end() + 18])
        v = float(m.group(1))
        if after_dp or re.search(r"(?:^|[^a-z])(down ?payment|deposit)|دفعه", before):
            ent["down_pct"] = v
            if after_dp:  # "20% down payment on 2m": drop the words so they don't turn the 2m into a cash amount
                work = _cut(work, m.end(), m.end() + after_dp.end())
        elif calc_goals or lex.cue_before["rate"].search(before) or re.match(r"\s*(rate|interest|apr)", work[m.end():m.end() + 12]):
            ent["rate"] = v
    work = _PCT.sub(lambda mm: " " * len(mm.group(0)), work)
    for m in list(_YEARS.finditer(work)):
        before = work[max(0, m.start() - 24):m.start()]
        after = work[m.end():m.end() + 16]
        if calc_goals or lex.cue_before["tenor"].search(before) or re.search(r"^\s*(mortgage|loan|term|tenor)", after):
            ent["tenor"] = int(m.group(1))
    work = _YEARS.sub(lambda mm: " " * len(mm.group(0)), work)

    # ---------------------------------------------------------------- amounts
    unlabeled: List[float] = []
    for m in _MONEY.finditer(work):
        unit = m.group(2)
        value = float(m.group(1)) * (_UNIT[unit] if unit else 1)
        if value < 1000:
            continue
        if not unit and 1990 <= value <= 2100 and _YEAR_CTX.search(work[max(0, m.start() - 8):m.start()]):
            continue
        role, per_month, annual = _role_for_amount(work, m.start(), m.end(), lex)
        if role == "income" and annual:
            value = value / 12
        if role == "rent":
            value = value * 12 if (per_month or (not annual and value < 20000)) else value
            role = "rent_annual"
        if role is None:
            unlabeled.append(value)
        else:
            ent[role] = value
    if unlabeled:
        slot = expected_slot if expected_slot in ("income", "price", "cash", "budget", "debt") else None
        if slot is None:
            slot = "price" if (set(raw_goals) & {"mortgage", "afford", "fees", "visa", "yield", "whatif"}
                               and "search" not in raw_goals) else "budget"
        ent.setdefault(slot, unlabeled[0])

    # ---------------------------------------------------------------- final goals
    filters_present = any(ent.get(k) is not None for k in ("area", "budget", "bedrooms", "type", "status"))
    goals = list(raw_goals)
    calc_entities = any(ent.get(k) is not None for k in ("rate", "tenor", "cash", "income", "debt", "price", "down_pct"))
    if "whatif" in goals and not calc_entities:
        goals.remove("whatif")
    if "area_info" in goals and ("area" not in ent):
        goals.remove("area_info")
    if ent.get("rent_annual") is not None and "yield" not in goals and not (set(goals) - {"greeting", "help", "reset"}):
        goals.append("yield")  # "rent is 90000 a year on a 1.2m flat" is a yield question, not a search
    others = set(goals) - {"greeting", "help", "reset"}
    strong = any(r.search(t) for r in lex.search_strong)
    weak = any(r.search(t) for r in lex.search_weak)
    wants_search = False
    if "reset" not in goals:
        if strong and filters_present:
            wants_search = True
            if "area_info" in goals:
                goals.remove("area_info")
        elif weak and filters_present and not others:
            wants_search = True
        elif not others and filters_present:
            wants_search = True
        elif not others and (strong or weak) and lex.property_nouns.search(t):
            wants_search = True  # "find me a property" -> the planner will ask what to search for
    if wants_search:
        goals.insert(0, "search")
        if ent.get("income") is not None and not ({"afford", "mortgage"} & set(goals)):
            goals.append("afford")  # a budget plus an income: also say whether that budget is realistic
        if ent.get("price") is not None and ent.get("budget") is None:
            ent["budget"] = ent["price"]  # "find a 2 million apartment": the amount is a ceiling
    if not (set(goals) - {"greeting", "help"}):
        # the user is just giving facts ("I earn 45k, the flat is 1.8m"): run the most useful check instead of ignoring them
        if ent.get("income") is not None and ent.get("price") is not None:
            goals.append("mortgage")
        elif ent.get("income") is not None:
            goals.append("afford")
    shortlist_op = None
    if "shortlist" in goals:
        if _SHORT_CLEAR.search(t):
            shortlist_op = "clear"
        elif _SHORT_SHOW.search(t) and not re.search(r"\bsave\b|احفظ", t):
            shortlist_op = "show"
        elif _SHORT_REMOVE.search(t) and refs:
            shortlist_op = "remove"
        else:
            shortlist_op = "add"
    if refs:
        ent["refs_present"] = True
    return NLU(language=language, text=t, goals=goals, entities=ent, refs=refs, shortlist_op=shortlist_op,
               filters_present=filters_present)


_GOAL_ORDER = ["reset", "greeting", "help", "afford", "mortgage", "fees", "visa", "yield", "legal", "compare",
               "whatif", "shortlist", "handoff", "area_info"]


def _regex_goals(t: str, lex: Lexicon) -> List[str]:
    out = []
    for name in _GOAL_ORDER:
        rule = lex.goal_rules[name]
        hit = any(r.search(t) for r in rule["regex"])
        if not hit and rule["all"]:
            hit = all(any(r.search(t) for r in group) for group in rule["all"])
        if hit:
            out.append(name)
    if "reset" in out:
        return ["reset"]
    return out
