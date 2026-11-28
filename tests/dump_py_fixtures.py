"""Dump the Python agent's replies for every fixture turn (used by the JS parity check)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.agent.core import Agent  # noqa: E402
from app.agent.memory import Session  # noqa: E402

agent = Agent()
cases = json.loads((ROOT / "tests/fixtures/agent_cases.json").read_text(encoding="utf-8"))
out = []
for c in cases:
    s, turns = Session(), []
    for t in c["turns"]:
        r = agent.handle(t["say"], s)
        turns.append({"goals": r["goals"], "ask": r["ask"], "blocks": [b["type"] for b in r["blocks"]], "answer": r["answer"],
                      "profile": r["profile"], "suggestions": [x["text"] for x in r["suggestions"]]})
    out.append(turns)
Path(sys.argv[1]).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
