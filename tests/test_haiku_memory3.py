"""haiku-memory-3, offline: a fake Agent Engine memory stands in for the SDK."""

import importlib.util
import json
from types import SimpleNamespace

import pytest

import agentic_utopia.agents.haiku_memory3 as hm3
from agentic_utopia.agents.haiku_memory3 import HaikuMemory3

from test_haiku_memory import Client, obs, play_three_rounds

# These three exercise the Agent Engine SDK, which is an optional extra.
needs_sdk = pytest.mark.skipif(
    importlib.util.find_spec("agent_engine_sdk_memory") is None,
    reason="needs the agentengine extra: uv run --extra agentengine pytest")

hm3.INDEX_WAIT = 0


class FakeMemory:
    """Records every call; build_context returns whatever was saved."""

    def __init__(self, down=False):
        self.calls, self.down, self.procedure = [], down, None

    def bind(self, ctx):
        if self.down:
            raise ConnectionError("no memory server")
        self.ctx = ctx
        return self

    def record_turn(self, **kw):
        self.calls.append(("record_turn", kw))

    def build_context(self, query, **kw):
        self.calls.append(("build_context", query))
        saved = [c for c in self.calls if c[0] == "save_episode"]
        text = "\n".join(f"<memory>{c[1].get('content') or c[1].get('text')}</memory>" for c in saved[:3])
        return SimpleNamespace(formatted_context=text, metadata=SimpleNamespace(memory_counts={"episodic": len(saved)}))

    def save_episode(self, **kw):
        self.calls.append(("save_episode", kw))

    def save_semantic(self, **kw):
        self.calls.append(("save_semantic", kw))
        if kw["label"].endswith(".rules"):
            self.procedure = kw["text"]
        return SimpleNamespace(id="s1")

    def get_semantic(self, label):
        return {"content": self.procedure} if label.endswith(".rules") and self.procedure else None


def agent(client, tmp_path, memory):
    a = HaikuMemory3(client=client, memory_dir=tmp_path, memory=memory)
    a.reset("L", 3, 30, 400)
    a.set_mechanism("block")
    return a


@needs_sdk
def test_turns_recorded_and_game_saved_to_agent_engine(tmp_path):
    m = FakeMemory()
    a = agent(Client(), tmp_path, m)
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    kinds = [c[0] for c in m.calls]
    assert kinds.count("record_turn") == 6  # 3 questions, 3 answers
    assert kinds.count("build_context") == 3 and kinds.count("save_episode") == 3
    assert m.procedure.startswith("## Fishing")  # the rules, saved as a semantic memory
    labels = [c[1]["label"] for c in m.calls if c[0] == "save_semantic"]
    assert "haiku-memory-3.record.overall" in labels and all(c[1]["upsert"] for c in m.calls if c[0] == "save_semantic")
    assert m.ctx.user_id == "haiku-memory-3" and m.ctx.session_id.startswith("haiku-memory-3-game-1-seed400-L-")
    assert (tmp_path / "rules.md").exists() and len((tmp_path / "contexts.jsonl").read_text().splitlines()) == 3


@needs_sdk
def test_the_next_game_is_shown_what_agent_engine_retrieves(tmp_path):
    m, c = FakeMemory(), Client()
    a = agent(c, tmp_path, m)
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    b = agent(c, tmp_path, m)
    b.act(obs(1))
    message = c.requests[-1]["messages"][-1]["content"]
    assert "MEMORY: what Agent Engine retrieved" in message and "Game 1, round" in message
    assert "## Fishing" in c.requests[-1]["system"][1]["text"]  # rules fetched from Agent Engine
    assert m.ctx.session_id.startswith("haiku-memory-3-game-2-seed400-L-")
    reflection = [r for r in c.requests if "playbook" in json.dumps(r.get("output_config", {}))]
    assert "## Fishing" not in reflection[0]["messages"][0]["content"]  # game 1 had no rules yet


def test_plays_without_memory_when_agent_engine_is_down(tmp_path):
    a = agent(Client(), tmp_path, FakeMemory(down=True))
    play_three_rounds(a)
    a.finish({"L": 100, "R": 90})
    assert a.session is None and "connect" in a.notes[-1]["memory_errors"][0]
    assert (tmp_path / "games.jsonl").exists()


@needs_sdk
def test_3a_ends_the_game_with_a_result_turn(tmp_path):
    from agentic_utopia.agents.haiku_memory3 import HaikuMemory3a

    m = FakeMemory()
    a = HaikuMemory3a(client=Client(), memory_dir=tmp_path, memory=m)
    a.reset("L", 3, 30, 400)
    a.set_mechanism("block")
    play_three_rounds(a)
    a.finish({"L": 130, "R": 120})
    turns = [c[1] for c in m.calls if c[0] == "record_turn"]
    assert len(turns) == 8 and turns[-2]["metadata"]["result"] and turns[-1]["role"] == "assistant"
    assert turns[-1]["content"] == "Looking back on this game: Fishing downgraded."
    text = turns[-2]["content"]
    assert text.startswith("GAME OVER. Final score: you 130, opponent 120 (you won by 10).")
    assert "- Round 1: started with 100 gold, 0 houses" in text and "bought ['crops']" in text
    assert m.ctx.user_id == "haiku-memory-3a"
