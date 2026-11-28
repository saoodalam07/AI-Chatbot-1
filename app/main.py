import json
import os
import threading
import time
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.orchestrator import Orchestrator
from app.agent.core import Agent
from app.agent.memory import SessionStore
from app.schemas import ChatRequest, ChatResponse, QueryRequest, QueryResponse

app = FastAPI(title="UAE Real Estate Buyer & Compliance Assistant", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_orchestrator: Orchestrator = None
_agent: Agent = None
_sessions = SessionStore()
LEADS_FILE = Path(os.getenv("LEADS_FILE", Path(__file__).resolve().parent.parent / "leads" / "leads.jsonl"))


def _record_lead(lead: dict) -> None:
    """Append a qualified lead to a jsonl file and, if LEAD_WEBHOOK_URL is set, POST it (best effort, off-thread)."""
    LEADS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LEADS_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(lead, ensure_ascii=False) + "\n")
    url = os.getenv("LEAD_WEBHOOK_URL")
    if url:
        def post():
            try:
                req = urllib.request.Request(url, json.dumps(lead).encode(), {"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=5)
            except Exception:
                pass
        threading.Thread(target=post, daemon=True).start()


@app.on_event("startup")
def startup():
    global _orchestrator, _agent
    _orchestrator = Orchestrator()
    _agent = Agent(retriever=_orchestrator.retriever, lead_sink=_record_lead)


@app.get("/health")
def health():
    return {"status": "ok", "app": "UAE Real Estate Buyer & Compliance Assistant"}


@app.post("/query", response_model=QueryResponse)
def query(request: QueryRequest):
    if not request.query or not request.query.strip():
        raise HTTPException(status_code=400, detail="query must not be empty")
    return _orchestrator.handle_query(request)


@app.get("/listings/stats")
def listings_stats():
    listings = _orchestrator.property_search.listings
    areas = sorted({l["area"] for l in listings})
    return {"total_listings": len(listings), "areas": areas}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    """Stateful agent: remembers the profile, shortlist and open question per session_id."""
    if not request.message or not request.message.strip():
        raise HTTPException(status_code=400, detail="message must not be empty")
    t0 = time.time()
    session = _sessions.get(request.session_id)
    reply = _agent.handle(request.message, session, request.language or "auto")
    reply["latency_ms"] = round((time.time() - t0) * 1000, 2)
    return reply


@app.get("/session/{session_id}")
def get_session(session_id: str):
    session = _sessions.peek(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="unknown or expired session")
    return session.to_dict()


@app.delete("/session/{session_id}")
def delete_session(session_id: str):
    return {"deleted": _sessions.delete(session_id)}


@app.get("/tools")
def tools():
    return {"tools": [
        {"name": "search", "does": "filter listings, with a visible relaxation ladder"},
        {"name": "afford", "does": "solve max loan / max price from income, debt and cash"},
        {"name": "mortgage", "does": "LTV and DBR check on one price"},
        {"name": "fees", "does": "DLD 4% + admin + mortgage registration"},
        {"name": "visa", "does": "Golden Visa equity test (cash and financed)"},
        {"name": "yield", "does": "gross / net rental yield"},
        {"name": "compare", "does": "side-by-side listings"},
        {"name": "whatif", "does": "re-run the last calculation with changes"},
        {"name": "legal", "does": "cited law retrieval with a relevance gate"},
        {"name": "shortlist", "does": "session shortlist"},
        {"name": "handoff", "does": "broker packet + lead record"},
    ]}
