import json
from pathlib import Path

import pytest

from app.agent import verifier
from app.agent.core import Agent
from app.agent.memory import Session
from app.agent.nlu import parse

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / "tests" / "fixtures" / "agent_cases.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def agent():
    return Agent()


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_conversation(agent, case):
    s = Session()
    for turn in case["turns"]:
        r = agent.handle(turn["say"], s)
        e = turn["expect"]
        ctx = "%s -> %s" % (turn["say"], r["answer"][:300])
        for g in e.get("goals", []):
            assert g in r["goals"], ctx
        if e.get("goals") == []:
            assert r["goals"] == [], ctx
        if "ask" in e:
            assert r["ask"] == e["ask"], ctx
        for b in e.get("blocks", []):
            assert b in [x["type"] for x in r["blocks"]], ctx
        if e.get("blocks") == []:
            assert r["blocks"] == [], ctx
        for sub in e.get("answer_has", []):
            assert sub in r["answer"], ctx
        for sub in e.get("answer_lacks", []):
            assert sub not in r["answer"], ctx
        if "verified" in e:
            assert r["verified"] is e["verified"], ctx + str(r["checks"])
        if "language" in e:
            assert r["language"] == e["language"], ctx
        if "shortlist_len" in e:
            assert len(r["shortlist"]) == e["shortlist_len"], ctx
        if "lead" in e:
            assert bool(r["lead"]) is e["lead"], ctx
        for k, v in e.get("profile", {}).items():
            assert r["profile"].get(k) == v, ctx
        for k in e.get("profile_lacks", []):
            assert k not in r["profile"], ctx
        if e.get("profile") == {}:
            assert r["profile"] == {}, ctx


def test_every_conversation_verifies(agent):
    for case in CASES:
        s = Session()
        for turn in case["turns"]:
            r = agent.handle(turn["say"], s)
            assert r["verified"], (case["name"], turn["say"], [c for c in r["checks"] if not c["ok"]])


def test_verifier_catches_fabricated_number(agent):
    s = Session()
    r = agent.handle("fees on 1.8m", s)
    allowed = verifier.allowed_numbers(agent, parse("fees on 1.8m", agent.lex), s, {"assumptions": []},
                                       {"results": {"fees": {"total_aed": 72430}}})
    assert verifier.check_numbers("Total AED 72,430.", allowed)["ok"]
    bad = verifier.check_numbers("Total AED 99,999.", allowed)
    assert not bad["ok"] and 99999.0 in [float(x) for x in [99999]]


def test_suggestions_round_trip_through_nlu(agent):
    """Every next-step chip must trigger the goal it advertises."""
    s = Session()
    seen = 0
    for q in ["hi", "2-bed in Dubai Marina under 2m", "I earn 45000 a month", "mortgage on 1.8m", "golden visa on 2.5m",
              "fees on 1.8m", "apartments in Business Bay under 2m"]:
        r = agent.handle(q, s)
        for sug in r["suggestions"]:
            if sug["goal"] is None:
                continue
            probe = Session()
            probe.last_results = ["P001", "P002", "P003"]
            probe.focus_id = "P001"
            n = parse(sug["text"], agent.lex)
            assert sug["goal"] in n.goals or (sug["goal"] == "afford" and "mortgage" in n.goals), (sug, n.goals)
            seen += 1
    assert seen >= 10


def test_example_chips_fill_their_slot(agent):
    from app.agent.core import SLOT_FILLED
    for prompt, slot in [("how much can I afford?", "income"), ("fees?", "price"), ("find me a property", "search_filters"),
                         ("rental yield on 1.2m", "rent")]:
        s = Session()
        r = agent.handle(prompt, s)
        assert r["ask"] == slot
        chip = [x for x in r["suggestions"] if x.get("slot") == slot][0]
        n = parse(chip["text"], agent.lex, "auto", slot)
        assert SLOT_FILLED[slot](n.entities), chip


def test_no_invented_defaults(agent):
    s = Session()
    r = agent.handle("what is my mortgage on a 1.8m flat", s)
    assert r["ask"] == "income" and r["blocks"] == []
    assert "income" not in s.profile


def test_data_copies_in_sync():
    for name in ("listings.json",):
        assert (ROOT / "docs" / name).read_bytes() == (ROOT / "app" / "data" / name).read_bytes()
    assert (ROOT / "docs" / "agent_lexicon.json").read_bytes() == (ROOT / "app" / "data" / "agent_lexicon.json").read_bytes()
