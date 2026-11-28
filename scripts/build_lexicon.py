"""
Builds app/data/agent_lexicon.json — the single source of truth for everything the agent *reads*
(area aliases, goal patterns, retrieval stop-words, financial constants, answer templates).

Both the Python agent (app/agent) and the browser agent (docs/assets/agent.js) load this exact file, so the
two implementations cannot drift on vocabulary, rules or wording. Regexes are written in the common subset of
Python `re` and JavaScript RegExp (no lookbehind, no named groups, no inline flags) and are matched against
lower-cased, Arabic-normalised text.

Run:  python scripts/build_lexicon.py     (also copies the data files the web demo needs into docs/)
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "app" / "data" / "agent_lexicon.json"

AREAS = {
    "Dubai Marina": ["dubai marina", "marina", "دبي مارينا", "مارينا"],
    "Jumeirah Village Circle": ["jumeirah village circle", "jvc", "قرية جميرا الدائرية", "جي في سي"],
    "Downtown Dubai": ["downtown dubai", "downtown", "burj khalifa", "وسط مدينة دبي", "داون تاون"],
    "Dubai Hills Estate": ["dubai hills estate", "dubai hills", "hills estate", "دبي هيلز"],
    "Business Bay": ["business bay", "الخليج التجاري", "بزنس باي"],
    "Arabian Ranches": ["arabian ranches", "ارابيان رانشز", "المرابع العربية"],
    "Palm Jumeirah": ["palm jumeirah", "the palm", "palm", "نخلة جميرا"],
    "Dubai Creek Harbour": ["dubai creek harbour", "creek harbour", "creek harbor", "dubai creek", "خور دبي"],
    "Emirates Hills": ["emirates hills", "تلال الامارات"],
}

OTHER_PLACES = [
    "abu dhabi", "sharjah", "ajman", "ras al khaimah", "fujairah", "umm al quwain", "al ain",
    "ابوظبي", "أبوظبي", "الشارقة", "عجمان", "رأس الخيمة", "الفجيرة", "العين",
]

TYPES = {
    "apartment": ["apartment", "apartments", "flat", "flats", "studio", "studios", "condo", "شقة", "شقق", "استوديو"],
    "villa": ["villa", "villas", "فيلا", "فلل"],
    "townhouse": ["townhouse", "townhouses", "town house", "town houses", "تاون هاوس"],
}

STATUSES = {
    "off-plan": ["off-plan", "off plan", "offplan", "under construction", "new launch", "new launches", "على الخارطة", "قيد الانشاء"],
    "ready": ["ready to move", "ready-to-move", "ready property", "ready properties", "move-in ready", "move in ready", "completed property", "جاهز", "جاهزة"],
}

# words ignored when judging whether a question is actually covered by the legal corpus
STOPWORDS = (
    "a an the and or but if of to in on at for from by with about as is are was were be been being do does did "
    "i me my we you your it its this that these those there here what which who whom how when where why can could "
    "would should will may might must shall please tell know want need get got give show let us just also any some "
    "more most much many very really than then so not no yes ok okay hi hello hey thanks thank today now current "
    "currently new latest dubai uae emirates emirate property properties real estate buy buying buyer buyers sell "
    "work works working explain describe mean means long take takes "
    "في من على الى عن مع هل ما ماذا كيف متى اين لماذا هذا هذه ذلك التي الذي انا لي لنا اريد ممكن لو او و"
).split()

GOALS = {
    "reset": {
        "regex": [
            r"\b(start over|start again|start fresh|reset|new search|forget (everything|all|my (details|profile|info))|clear (my )?(profile|details|everything|memory))\b",
            r"ابدا من جديد|امسح كل شيء",
        ]
    },
    "greeting": {
        "regex": [
            r"^\s*(hi|hello|hey|hiya|salam|salaam|assalam[a-z ]{0,12}|good (morning|evening|afternoon))\b[\s!.,?]*$",
            r"^\s*(مرحبا|اهلا|السلام عليكم|هلا)[\s!.,؟]*$",
        ]
    },
    "help": {
        "regex": [
            r"^\s*(help|help me)[\s!.?]*$",
            r"\b(what can you do|what do you do|how (does|do) (this|you|it) work|your (capabilities|features))\b",
            r"ماذا تستطيع|كيف تعمل",
        ]
    },
    "afford": {
        "regex": [
            r"\bafford(able|ability)?\b",
            r"\bhow much\b[a-z ]{0,30}\b(can|could|would|will) i\b",
            r"\bwhat (can|could) i (buy|get|borrow)\b",
            r"\bcan i (buy|get a (mortgage|loan)|borrow)\b",
            r"\bborrowing (power|capacity)\b",
            r"\b(max(imum)?|highest) (price|loan|budget) (i|for me)\b",
            r"كم اقدر|اقدر اشتري|كم استطيع|هل استطيع شراء|القدره الشرائيه|هل يمكنني شراء",
        ]
    },
    "mortgage": {
        "regex": [
            r"\b(mortgages?|home loans?|housing loans?|property loans?|ltv|loan to value|dbr|debt burden|down ?payments?|financ(e|ing)|instal+ments?|emi|interest rates?|lender)\b",
            r"قرض|رهن|تمويل|دفعه اولى|قسط|نسبه التمويل",
        ]
    },
    "fees": {
        "regex": [
            r"\b(fees?|transaction costs?|closing costs?|transfer costs?|dld|registration costs?|upfront costs?|hidden costs?|total costs?|extra costs?|how much (cash|extra))\b",
            r"رسوم|تكاليف|دائره الاراضي|مصاريف",
        ]
    },
    "visa": {
        "regex": [
            r"\b(golden visa|residency|residence visa|visa|10[- ]year visa)\b",
            r"تاشيره|اقامه|الذهبيه",
        ]
    },
    "yield": {
        "regex": [
            r"\b(yields?|roi|return on investment|rental (returns?|income)|rent (it )?out|payback|cash ?flow|net return)\b",
            r"العائد الايجاري|عائد ايجاري|العائد",
        ]
    },
    "legal": {
        "regex": [
            r"\b(laws?|legal|rera|ejari|escrow|oqood|disputes?|tenants?|landlords?|eviction|rent increase|rental increase|security deposit|title deed|service charges?|freehold|leasehold|regulations?|regulated|rights|rules?|requirements?|allowed to|permitted)\b",
            r"\b(process|procedure|steps|documents?|paperwork|how do i (buy|register|rent))\b",
            r"قانون|قوانين|ايجاري|ضمان|نزاع|مستاجر|مؤجر|اخلاء|لوائح|تنظيم|رسوم الخدمه|تملك حر",
        ]
    },
    "compare": {
        "regex": [
            r"\b(compare|comparison|versus|vs\.?|difference between|which (one )?is better|better (value|deal|option|buy)|side by side|pros and cons)\b",
            r"قارن|مقارنه|الفرق بين|ايهما افضل",
        ]
    },
    "whatif": {
        "regex": [
            r"\b(what if|what about if|suppose|supposing|what happens if|how would (it|that|this) change|if (the |my |i )?(rate|interest|income|salary|down ?payment|deposit|tenor|term|price|pay|put)\b)",
            r"ماذا لو|ماذا يحدث لو|لو كان",
        ]
    },
    "shortlist": {
        "regex": [
            r"\b(shortlist|short list|bookmark|favou?rites?|save (it|this|that|them|these|those|the|#?\d|p\d{3})|saved (listings?|properties|ones)|unsave)\b",
            r"احفظ|المفضله|القائمه المختصره",
        ]
    },
    "handoff": {
        "all": [
            [
                r"\b(broker|brokers|real estate agent|advisor|adviser|consultant|human|someone|a person|viewing|viewings|representative|specialist)\b",
                r"وسيط|مستشار|معاينه|شخص",
            ],
            [
                r"\b(send|forward|share|pass on|talk|speak|connect|contact|call|book|arrange|schedule|meet|reach|get in touch|hand( me)? (off|over)|introduce|refer|set up|organi[sz]e)\b",
                r"ارسل|تواصل|اتصل|احجز|حدد موعد|اتحدث",
            ],
        ]
    },
    "area_info": {
        "regex": [
            r"\b(tell me about|how (is|are)|what('s| is| are) .{0,24}\blike\b|is .{0,30}\b(good|worth|ok|okay)\b|average (price|prices|yield)|price per (sq|square)|insights?|market (in|for|of)|neighbou?rhood|area guide)\b",
            r"اخبرني عن|معلومات عن|متوسط السعر|كيف هي",
        ],
        "requires": "area",
    },
}

# "go and look for properties" verbs. STRONG verbs search whenever a search filter (area / budget / bedrooms / type /
# status) is present; WEAK verbs (buy, purchase...) only search when nothing else is being asked, so
# "what are the fees when buying in Marina" does not also dump listings.
SEARCH_STRONG = [
    r"\b(find|show|search|look(ing)? for|recommend|suggest|browse|list|options|get me|give me|interested in|i (want|need|am after|would like)|i'?m after|looking to buy)\b",
    r"ابحث|اريد|ابغى|ارني|اعرض",
]
SEARCH_WEAK = [
    r"\b(buy(ing)?|purchase|any|available)\b",
    r"اشتري|شراء",
]
PROPERTY_NOUNS = r"\b(apartments?|flats?|villas?|townhouses?|studios?|properties|property|listings?|homes?|houses?|units?)\b|شقه|شقق|فيلا|عقار"

# context cues used to decide what an amount in the user's message *is* (income, debt, cash, price, budget, rent...)
CUES = {
    "income": r"(income|salary|salaries|earn|earns|earning|earnings|make|makes|paid|wage|take home|دخل|راتب)",
    "debt": r"(debt|debts|liabilit\w*|obligations?|emi|existing|car loan|credit card|other loans?|installments?|instalments?|ديون|دين|التزامات)",
    "cash": r"(savings|saved|saving|cash|down ?payment|deposit|put down|upfront|capital|مدخرات|دفعه اولى|نقد)",
    "price": r"(price|priced|cost|costs|worth|value|valued|asking|property is|flat is|apartment is|villa is|unit is|home is|house is|listing is|سعر)",
    "budget": r"(budget|under|below|max|maximum|up to|upto|within|less than|at most|no more than|not more than|around|about|approximately|approx|ميزانيه|حتى|اقل من)",
    "rent": r"(rent|rental|rents|ايجار)",
    "rate": r"(rate|interest|apr|فائده|معدل)",
    "tenor": r"(tenor|term|over|for|period|مده)",
    "income_after": r"^\s*(per month |a month |monthly |/month )?(income|salary|take home|دخل|راتب)",
    "cash_after": r"^\s*(in )?(savings|saved|cash|available|for (the )?down ?payment|to put down|as (a )?down ?payment|deposit)",
    "debt_after": r"^\s*(per month |a month |monthly |/month )?(in )?(debt|debts|obligations?|emi|car loan|credit card|loans?|installments?|instalments?|ديون|دين)",
    "budget_after": r"^\s*(budget|max|maximum|ceiling|limit)",
    "price_after": r"^\s*(property|flat|apartment|villa|unit|home|house|townhouse|listing|studio|شقه|فيلا)",
    "per_month_after": r"^\s*(per month|a month|monthly|/month|/mo|pm|each month|شهريا|في الشهر)",
    "per_year_after": r"^\s*(per year|a year|annual|annually|yearly|/year|/yr|p\.a|سنويا|في السنه)",
    "annual_before": r"(annual|yearly|سنوي)",
}

# which law section backs which goal (used for deterministic, cited grounding next to calculator output)
TOPIC_DOCS = {
    "fees": "RE-DLD-FEES",
    "visa": "RE-GOLDEN-VISA",
    "mortgage": "RE-MORTGAGE-CAPS",
    "afford": "RE-MORTGAGE-CAPS",
}

CONSTANTS = {
    "ltv_first_under_5m": 0.80,
    "ltv_first_over_5m": 0.70,
    "ltv_second_plus": 0.65,
    "ltv_offplan": 0.50,
    "ltv_price_tier_aed": 5000000,
    "dbr_max": 0.50,
    "default_rate_pct": 4.5,
    "default_tenor_years": 25,
    "golden_visa_threshold_aed": 2000000,
    "dld_fee_rate": 0.04,
    "dld_admin_fee_aed": 430,
    "mortgage_reg_rate": 0.0025,
    "budget_stretch_steps_pct": [15, 30],
    "relevance_min_coverage": 0.34,
    "bm25_weight": 0.4,
    "dense_weight": 0.6,
}


def build() -> dict:
    from agent_i18n import I18N  # noqa: E402  (kept in a sibling file so this one stays readable)

    return {
        "version": 1,
        "areas": AREAS,
        "other_places": OTHER_PLACES,
        "types": TYPES,
        "statuses": STATUSES,
        "stopwords": STOPWORDS,
        "goals": GOALS,
        "search_strong": SEARCH_STRONG,
        "search_weak": SEARCH_WEAK,
        "property_nouns": PROPERTY_NOUNS,
        "cues": CUES,
        "topic_docs": TOPIC_DOCS,
        "constants": CONSTANTS,
        "i18n": I18N,
    }


def main():
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    data = build()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    docs = ROOT / "docs"
    shutil.copyfile(OUT, docs / "agent_lexicon.json")
    shutil.copyfile(ROOT / "app" / "data" / "listings.json", docs / "listings.json")
    shutil.copyfile(ROOT / "app" / "data" / "re_law_sections.json", docs / "corpus.json")
    print("wrote", OUT.relative_to(ROOT), "and synced docs/ data files")


if __name__ == "__main__":
    main()
