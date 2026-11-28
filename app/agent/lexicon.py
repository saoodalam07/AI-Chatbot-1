"""Loads app/data/agent_lexicon.json (built by scripts/build_lexicon.py) and pre-compiles its patterns."""
import json
import re
from pathlib import Path

from app.agent.text import normalize_arabic

LEXICON_PATH = Path(__file__).resolve().parents[1] / "data" / "agent_lexicon.json"


def _n(s: str) -> str:
    return normalize_arabic(s.lower())


def _latin_boundary(pattern: str) -> str:
    """Cue words must not match inside longer Latin words ('rent' in 'current'); Arabic cues have no such issue."""
    return r"(?:^|[^a-z])(?:" + pattern + r")(?![a-z])"


class Lexicon:
    def __init__(self, path: Path = LEXICON_PATH):
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        self.raw = raw
        self.constants = raw["constants"]
        self.i18n = raw["i18n"]
        self.topic_docs = raw["topic_docs"]
        self.stopwords = set(_n(w) for w in raw["stopwords"])
        self.areas = {canon: [_n(a) for a in aliases] for canon, aliases in raw["areas"].items()}
        self.other_places = [_n(p) for p in raw["other_places"]]
        self.types = {k: [_n(a) for a in v] for k, v in raw["types"].items()}
        self.statuses = {k: [_n(a) for a in v] for k, v in raw["statuses"].items()}

        def comp(pats):
            return [re.compile(_n(p)) for p in pats]

        self.goal_rules = {}
        for name, rule in raw["goals"].items():
            self.goal_rules[name] = {
                "regex": comp(rule.get("regex", [])),
                "all": [comp(group) for group in rule.get("all", [])],
                "requires": rule.get("requires"),
            }
        self.search_strong = comp(raw["search_strong"])
        self.search_weak = comp(raw["search_weak"])
        self.property_nouns = re.compile(_n(raw["property_nouns"]))
        cues = raw["cues"]
        self.cue_before = {k: re.compile(_latin_boundary(_n(cues[k]))) for k in
                           ("income", "debt", "cash", "price", "budget", "rent", "rate", "tenor", "annual_before")}
        self.cue_after = {k: re.compile(_n(cues[k])) for k in
                          ("income_after", "debt_after", "cash_after", "budget_after", "price_after", "per_month_after", "per_year_after")}

    def t(self, lang: str, key: str, **kw) -> str:
        from app.agent.text import fmt

        table = self.i18n.get(lang) or self.i18n["en"]
        template = table.get(key)
        if template is None:
            template = self.i18n["en"][key]
        return fmt(template, **kw)


_cached = None


def get_lexicon() -> Lexicon:
    global _cached
    if _cached is None:
        _cached = Lexicon()
    return _cached
