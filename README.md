# UAE Real Estate Buyer & Compliance Assistant

An **agent** for UAE property buyers. It does not just answer one message at a
time: it works out the goals in a message, plans the tool steps, asks for
exactly what is missing, runs the tools, checks its own draft, and remembers
the conversation. Bilingual (EN/AR). **No API key, no LLM** — every decision is
a rule you can read and test.

## Try it

Open `docs/index.html` through any static server (or the GitHub Pages link).
Everything runs in the browser; no backend needed.

```bash
python -m http.server 8000 -d docs     # then open http://localhost:8000
```

## How the agent works

```
message ─► Understand ─► Plan ─► Act (tools) ─► Verify ─► Respond
              │            │         │             │          │
        goals + labelled   steps,    search, afford,   numbers trace   text + cards
        amounts            asks      mortgage, fees,   to tools,       + next-step
                           what is   visa, yield,      verdicts        chips
                           missing   compare, what-if, re-derived
                                     law, shortlist,
                                     hand-off
                       session memory: profile · shortlist · last calculation · open question
```

- **Understand** (`app/agent/nlu.py`): a message is a *set* of goals, e.g.
  "find a flat in Marina, what are the fees and do I get a Golden Visa" is
  three goals. Amounts are labelled by the words around them (income, debt,
  cash, price, budget, rent), never guessed from their size.
- **Plan** (`planner.py`): turns goals into ordered tool steps. If something
  is missing it asks for that one thing and resumes when you answer. It never
  invents your income or a price; any assumption it does make (first property,
  4.5% over 25 years, price of the listing you pointed at) is stated in the reply.
- **Act** (`tools.py`, `finance.py`): tools chain — your income sets a price
  ceiling for the search; a search with no results widens the filters one
  visible step at a time and says so. Affordability is solved (max loan from DBR,
  max price from your cash by bisection), not guessed.
- **Verify** (`verifier.py`): before answering, the agent checks its own
  draft: every figure must trace to a tool output or to your input, verdicts
  are re-derived from the inputs, search results must satisfy the filters
  shown, a law answer must cite a source (or say it found none).
- **Remember** (`memory.py`): profile, shortlist, last calculation and the open
  question survive across turns, so "what if the rate is 5.5%?" or "compare
  the first two" work.
- **Hand off**: packages profile + shortlist + contact into a broker packet and
  records a lead only after you give a phone or email.

The page shows all of this: a "How I got this" panel per answer (goals, plan,
self-checks, trace of what actually ran), result cards, a compare table, a
shortlist, next-step chips, and a memory strip with a reset button.

## Two implementations, one behaviour

| | Python (`app/agent/`) | Browser (`docs/assets/agent.js`) |
|---|---|---|
| Used by | FastAPI `POST /chat` | the static page / GitHub Pages |
| Language rules | `app/data/agent_lexicon.json` | the same file, copied to `docs/` |
| Law retrieval | BM25 + TF-IDF/SVD hybrid | BM25 + char n-gram TF-IDF (same relevance gate) |

`tests/fixtures/agent_cases.json` holds the conversations both versions must
pass; `tests/run_js_fixtures.js` runs them in Node and, given a dump from
`tests/dump_py_fixtures.py`, diffs answer text, goals, blocks, profile and
suggestions turn by turn.

## Demo mode vs. production mode

Same honesty pattern as the tax project:

| Component | This repo, out of the box | Production swap |
|---|---|---|
| Retrieval | BM25 + character-bigram cosine similarity (client-side JS or offline Python) | Real multilingual embedding model (`sentence-transformers`, e.g. `intfloat/multilingual-e5-large`) + a real vector DB |
| Agent brain | Rule-based planner/executor, deterministic and testable | An LLM can replace the *understand* and *compose* steps; the tools, planner contract and verifier stay |
| Listings data | 32 synthetic sample listings | Live feed from a real listings API/CRM |
| Legal corpus | 9 representative regulatory sections, bilingual | Full ingestion of DLD/RERA/Central Bank published text |

## Running the Python backend (optional — the static frontend needs none of this)

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

```bash
# stateful agent: the session_id returned in the first reply keeps memory
curl -X POST http://localhost:8000/chat -H "Content-Type: application/json" \
  -d '{"message": "I earn 45,000 a month and have 600k saved"}'
curl -X POST http://localhost:8000/chat -H "Content-Type: application/json" \
  -d '{"message": "2-bed in Dubai Marina under 2m", "session_id": "<id from above>"}'
```

Other endpoints: `GET /session/{id}`, `DELETE /session/{id}`, `GET /tools`, and the
original stateless `POST /query`. Qualified leads (contact given) are appended to
`leads/leads.jsonl` and, if `LEAD_WEBHOOK_URL` is set, POSTed there.

## Tests

```bash
python -m pytest tests/ -v                       # Python agent + original suite
python tests/dump_py_fixtures.py /tmp/py.json && node tests/run_js_fixtures.js /tmp/py.json   # browser parity
```

Covers goal extraction, amount labelling, pending-question resume, no silent
defaults, relaxation, what-if, compare/shortlist/hand-off, Arabic, the
verifier catching a fabricated number, next-step chips round-tripping through
the parser, and that the `docs/` data copies match `app/data/`.

## Deploy (same pattern as the tax project)

Push to GitHub, then **Settings → Pages → Source**: deploy from branch
`main`, folder `/docs`. Live in about a minute, no backend, no API keys.

## Honest limitations

- It is rule-based: it understands the phrasings in `agent_lexicon.json` (EN/AR),
  not arbitrary language. An unclear message gets a "try for example…" reply,
  not a guess. Extending coverage means editing `scripts/build_lexicon.py`.
- Listings are 32 synthetic samples, not a live market feed.
- The legal/financial rules in the demo corpus (LTV caps, 50% DBR, DLD 4% +
  fees, Golden Visa AED 2,000,000 paid-up equity) are a point-in-time snapshot.
  Verify them with the bank, DLD or ICP before relying on any figure.
- The calculators assume a UAE-resident buyer on standard terms; UAE-national
  and non-resident rules are not modelled (the agent says so if you mention it).
- Browser retrieval uses character n-grams, not semantic embeddings, so the
  cited sections can differ slightly from the Python backend's ranking.
- In the browser demo the "lead" stays in your session; only the FastAPI
  backend can persist it.

## Rebuilding the lexicon

`python scripts/build_lexicon.py` regenerates `app/data/agent_lexicon.json` and
copies it, `listings.json` and `corpus.json` into `docs/`.
