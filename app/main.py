from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.orchestrator import Orchestrator
from app.schemas import QueryRequest, QueryResponse

app = FastAPI(title="UAE Real Estate Buyer & Compliance Assistant", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_orchestrator: Orchestrator = None


@app.on_event("startup")
def startup():
    global _orchestrator
    _orchestrator = Orchestrator()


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
