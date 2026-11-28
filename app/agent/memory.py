"""
Session memory. The old backend was stateless (the browser had to send `turn_count` and every slot each time);
the agent now remembers the buyer profile, the listings it showed, the shortlist, what it was in the middle of
(`pending`) and the last calculation (so "what if the rate is 5.5%?" has something to vary).
"""
import copy
import time
import uuid
from typing import Dict, List, Optional

PROFILE_KEYS = ["budget", "area", "bedrooms", "bedrooms_op", "type", "status", "income", "debt", "cash", "price",
                "rate", "tenor", "rent_annual", "first_property", "nationality", "down_pct"]


class Session:
    def __init__(self, session_id: Optional[str] = None):
        self.id = session_id or uuid.uuid4().hex[:12]
        self.profile: Dict = {}
        self.shortlist: List[str] = []
        self.last_results: List[str] = []      # listing ids in the order they were last shown
        self.focus_id: Optional[str] = None    # the one listing the conversation is currently about
        self.last_calc: Optional[Dict] = None  # {"kind": "afford" | "mortgage", "params": {...}}
        self.pending: Optional[Dict] = None    # {"goals": [...], "slot": "income"} — resumed when the user answers
        self.contact: Dict = {}
        self.turn_count = 0
        self.lead_ids: List[str] = []
        self.searched = False
        self.created = time.time()
        self.updated = self.created

    def reset(self):
        self.__init__(self.id)

    def to_dict(self) -> Dict:
        return {
            "id": self.id, "profile": copy.deepcopy(self.profile), "shortlist": list(self.shortlist),
            "last_results": list(self.last_results), "focus_id": self.focus_id, "last_calc": copy.deepcopy(self.last_calc),
            "pending": copy.deepcopy(self.pending), "contact": dict(self.contact), "turn_count": self.turn_count,
            "searched": self.searched,
        }


class SessionStore:
    """In-memory store with a TTL and a size cap (a demo backend, not a database)."""

    def __init__(self, ttl_seconds: int = 7200, max_sessions: int = 500):
        self._items: Dict[str, Session] = {}
        self.ttl = ttl_seconds
        self.max = max_sessions

    def get(self, session_id: Optional[str]) -> Session:
        self._evict()
        if session_id and session_id in self._items:
            s = self._items[session_id]
        else:
            s = Session(session_id if session_id else None)
            self._items[s.id] = s
        s.updated = time.time()
        return s

    def peek(self, session_id: str) -> Optional[Session]:
        return self._items.get(session_id)

    def delete(self, session_id: str) -> bool:
        return self._items.pop(session_id, None) is not None

    def _evict(self):
        now = time.time()
        for k in [k for k, v in self._items.items() if now - v.updated > self.ttl]:
            del self._items[k]
        if len(self._items) >= self.max:
            for k, _ in sorted(self._items.items(), key=lambda kv: kv[1].updated)[: len(self._items) - self.max + 1]:
                del self._items[k]
