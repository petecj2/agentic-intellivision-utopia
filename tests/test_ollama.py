"""Local models: the Ollama client stands in for the Anthropic one (no network)."""

import io
import json
from types import SimpleNamespace

from agentic_utopia.agents import ollama
from agentic_utopia.agents.ollama import OllamaClient, make_local, parse_spec


def fake_urlopen(captured, answer='{"buy": ["crops"], "rebels": 0, "fish": true, "reason": "r"}', done="stop"):
    def urlopen(req, timeout=None):
        captured.append(json.loads(req.data))
        return io.BytesIO(json.dumps({"message": {"content": answer}, "done_reason": done,
                                      "prompt_eval_count": 3000, "eval_count": 80}).encode())
    return urlopen


def test_it_translates_an_anthropic_style_request(monkeypatch):
    sent = []
    monkeypatch.setattr(ollama.urllib.request, "urlopen", fake_urlopen(sent))
    r = OllamaClient("qwen3:4b").messages.create(
        model="ignored", max_tokens=6000,
        system=[{"type": "text", "text": "RULES", "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": "MEM"}],
        messages=[{"role": "user", "content": "round 1"},
                  {"role": "assistant", "content": [SimpleNamespace(type="thinking", thinking=""),
                                                    SimpleNamespace(type="text", text='{"buy": []}')]},
                  {"role": "user", "content": "round 2"}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": {"type": "object"}}})
    body = sent[0]
    assert body["model"] == "qwen3:4b" and body["format"] == {"type": "object"}
    assert body["messages"][0] == {"role": "system", "content": "RULES\n\nMEM"}
    assert body["messages"][2] == {"role": "assistant", "content": '{"buy": []}'}
    assert r.stop_reason == "end_turn" and json.loads(r.content[0].text)["fish"] is True
    assert r.usage.input_tokens == 0 and r.usage.local_input_tokens == 3000  # no API cost logged


def test_a_cut_off_answer_reads_as_max_tokens(monkeypatch):
    monkeypatch.setattr(ollama.urllib.request, "urlopen", fake_urlopen([], done="length"))
    assert OllamaClient("m").messages.create(messages=[{"role": "user", "content": "x"}]).stop_reason == "max_tokens"


def test_specs_pick_the_agent_and_a_memory_folder_per_model():
    assert parse_spec("haiku-fa@ollama:qwen3.6:35b-a3b") == ("haiku-fa", "qwen3.6:35b-a3b")
    assert parse_spec("haiku-fa") is None
    plain = make_local("haiku-fa@ollama:qwen3:4b")
    assert plain.FISH_ADVISOR and isinstance(plain.client, OllamaClient) and plain.MODEL == "qwen3:4b"
    mem = make_local("haiku-memory-2-fa@ollama:qwen3:4b")
    assert mem.memory_dir.name == "haiku-memory-2-fa@ollama-qwen3-4b"


def test_a_claude_model_spec_sets_the_model_its_price_and_its_own_memory_folder():
    from agentic_utopia.agents import specs
    from agentic_utopia.agents.haiku import call_cost

    agent = specs.build("haiku-memory-2[]@claude:claude-sonnet-5-5")
    assert agent.MODEL == "claude-sonnet-5-5" and agent.switches == frozenset()
    assert agent.memory_dir.name == "haiku-memory-2[]@claude-claude-sonnet-5-5"

    class U:
        input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens = 1e6, 1e6, 1e6, 1e6

    assert call_cost(U(), "claude-sonnet-5-5") == 20 * call_cost(U(), "claude-haiku-5-5")
    assert call_cost(U(), "qwen3:4b") == 0.0


def test_claude_memory_2_is_haiku_memory_2_on_any_claude_model_with_its_own_folder(monkeypatch):
    from agentic_utopia.agents import specs
    from agentic_utopia.agents.baselines import REGISTRY

    monkeypatch.setenv("UTOPIA_MEMORY_COPY", "3")
    plain = REGISTRY["claude-memory-2"]()
    assert plain.MODEL == "claude-haiku-5-5" and plain.memory_dir.name == "claude-memory-2-copy3"
    sonnet = specs.build("claude-memory-2[]@claude:claude-sonnet-5-5")
    assert sonnet.MODEL == "claude-sonnet-5-5" and sonnet.memory_dir.name == "claude-memory-2[]@claude-claude-sonnet-5-5-copy3"
