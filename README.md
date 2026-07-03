# UAE Real Estate Buyer & Compliance Assistant

A multi-agent assistant for UAE property buyers — structured property
search, deterministic mortgage/Golden-Visa/transaction-cost calculators,
and RERA/DLD regulatory Q&A, bilingual (EN/AR), grounded in cited sources.

This is the second build in a two-project pattern: the first (the
[UAE Corporate Tax Copilot](../uae-tax-copilot)) proved hybrid retrieval +
deterministic calculation as an architecture. This one applies the same
discipline to a new domain and adds a capability the tax project didn't
need: **structured search over a dataset with hard constraints**, plus
**multi-turn slot filling** across a conversation.

## Try it

Open `docs/index.html` (or the deployed GitHub Pages link) — it's a full
chat interface that runs entirely in your browser, no backend required.

## What's new here vs. the tax project

| | Tax Copilot | This project |
|---|---|---|
| Retrieval | Unstructured legal text only | Adds **structured filtering** — a `PropertySearchAgent` filters a listings dataset by budget/bedrooms/area, a fundamentally different pattern from semantic search |
| Calculation | Tax rate/SBR eligibility | Mortgage LTV/DBR, Golden Visa equity threshold, DLD transaction costs, rental yield — same "never let the LLM compute this" rule |
| Conversation | Single-shot Q&A | **Multi-turn slot filling** — budget, area, bedrooms, income persist and accumulate across turns, visible live in the "buyer profile" strip |
| Business logic | N/A | **Lead qualification** — a transparent, rule-based signal (not a black box) that surfaces a broker-handoff suggestion once a conversation shows real buying intent |

## Agents

1. **Router** — language + intent detection, and slot extraction (budget, area, bedroom count, income) from free text
2. **Property Search** — structured filtering over `listings.json`; deliberately not semantic search, since "under AED 1.5M" is a hard constraint, not a similarity score
3. **Retrieval** — hybrid BM25 + character-similarity search over RERA/DLD/Central Bank regulatory text, bilingual EN/AR
4. **Calculation** — mortgage LTV/DBR, Golden Visa eligibility, DLD transaction costs, rental yield — all rule-based
5. **Synthesis** — grounds an answer in retrieved law, search results, and calculations; never asked to invent a number
6. **Compliance** — disclaimer + citation guard, plus the lead-qualification signal

## Demo mode vs. production mode

Same honesty pattern as the tax project:

| Component | This repo, out of the box | Production swap |
|---|---|---|
| Retrieval | BM25 + character-bigram cosine similarity (client-side JS or offline Python) | Real multilingual embedding model (`sentence-transformers`, e.g. `intfloat/multilingual-e5-large`) + a real vector DB |
| Synthesis | Template-grounded, deterministic | A real LLM call (Claude/GPT/local model) — see `app/agents/synthesis_agent.py`, swap `LLMClient.generate()` |
| Listings data | 32 synthetic sample listings | Live feed from a real listings API/CRM |
| Legal corpus | 9 representative regulatory sections, bilingual | Full ingestion of DLD/RERA/Central Bank published text |

## Running the Python backend (optional — the static frontend needs none of this)

```bash
pip install -r requirements.txt   # or: pip install fastapi uvicorn rank-bm25 scikit-learn numpy
uvicorn app.main:app --reload
```

```bash
curl -X POST http://localhost:8000/query -H "Content-Type: application/json" -d '{
  "query": "Find me a 2 bedroom apartment in JVC under 1.5 million",
  "turn_count": 2
}'
```

## Tests

```bash
python -m pytest tests/ -v
```
15/15 passing — covers language detection, intent classification, slot
extraction, property filtering, mortgage/Golden-Visa/transaction-cost math,
and bilingual retrieval. The client-side JS logic is separately verified
against the same test cases (24/24 passing) to confirm the browser demo
and the Python backend agree.

## Deploy (same pattern as the tax project)

Push to GitHub, then **Settings → Pages → Source**: deploy from branch
`main`, folder `/docs`. Live in about a minute, no backend, no API keys.

## Honest limitations

- Listings are synthetic sample data, not a live market feed
- The mortgage instalment calculation assumes a representative rate/tenor
  for illustration — always confirm with an actual bank quote
- Client-side retrieval uses character-bigram similarity, not true semantic
  embeddings — good enough to demo the architecture, not production-grade
  cross-lingual matching
