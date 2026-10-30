"""The OpenRouter and Jev clients behind the strategists (agents/openrouter.py), with the network mocked."""

import json

from agentic_utopia.agents import openrouter, specs
from agentic_utopia.agents.haiku import call_cost

SCHEMA = {"type": "object", "properties": {"arm": {"type": "string", "enum": ["planner", "pt-raid", "rebels"]},
                                           "reason": {"type": "string"}},
          "required": ["arm", "reason"], "additionalProperties": False}
MESSAGE = ("DECISION POINT: round 11 of 30.\n\nMENU:\n- planner: code-planner-fish's own plan.\n"
           "- pt-raid: a PT boat hunts the opponent's fishing boat. Look-ahead +0 against the planner.\n"
           "- rebels: 3 a round beyond a reserve of 60.\n\nYOUR SITUATION: ...")


def call(client, monkeypatch, reply):
    sent = {}

    def post(url, body):
        sent["url"], sent["body"] = url, body
        return reply
    monkeypatch.setattr(openrouter, "_post", post)
    r = client.messages.create(model="m", max_tokens=6000, system=[{"type": "text", "text": "RULES"}],
                               messages=[{"role": "user", "content": MESSAGE}],
                               output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}})
    return r, sent


def test_specs_take_openrouter_and_jev():
    assert specs.parse("claude-strategy-memory-recall@openrouter:liquid/lfm-2.5-24b-a2b") == (
        "claude-strategy-memory-recall", None, "openrouter:liquid/lfm-2.5-24b-a2b")
    assert specs.parse("claude-strategy-memory-recall@jev:typesafe/jev-1.13")[2] == "jev:typesafe/jev-1.13"
    agent = specs.build("claude-strategy-memory-recall@jev:typesafe/jev-1.13")
    assert isinstance(agent.client, openrouter.JevClient) and agent.MODEL == "typesafe/jev-1.13"
    assert agent.memory_dir.name == "claude-strategy-memory-recall@jev-typesafe-jev-1.13"


def test_openrouter_sends_the_schema_and_reads_the_answer(monkeypatch):
    reply = {"id": "gen-1", "choices": [{"finish_reason": "stop", "message": {"content": '{"arm": "rebels", "reason": "r"}'}}],
             "usage": {"prompt_tokens": 900, "completion_tokens": 400, "cost": 0.0003}}
    r, sent = call(openrouter.OpenRouterClient("liquid/lfm-2.5-24b-a2b"), monkeypatch, reply)
    body = sent["body"]
    assert sent["url"] == openrouter.CHAT_URL and body["model"] == "liquid/lfm-2.5-24b-a2b"
    assert body["messages"][0] == {"role": "system", "content": "RULES"} and body["max_tokens"] == 6000
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA and body["response_format"]["json_schema"]["strict"]
    assert json.loads(r.content[0].text)["arm"] == "rebels" and r.stop_reason == "end_turn"
    assert call_cost(r.usage, "liquid/lfm-2.5-24b-a2b") == 0.0003


def test_jev_gets_the_menu_as_options_and_answers_as_json(monkeypatch):
    reply = {"id": "gen-dec-1", "answers": {"arm": {"type": "choice", "choice": "pt-raid",
                                                    "probabilities": {"planner": 0.2, "pt-raid": 0.7, "rebels": 0.1},
                                                    "confidence": 0.7}},
             "usage": {"input_tokens": 1200, "output_tokens": 45, "cost": 2e-05}}
    r, sent = call(openrouter.JevClient("typesafe/jev-1.13"), monkeypatch, reply)
    body = sent["body"]
    assert sent["url"] == openrouter.DECISIONS_URL and body["state"] == {"briefing": MESSAGE}
    q = body["questions"]["arm"]
    assert q["type"] == "choice" and q["instructions"]["task"] == "RULES"
    assert q["criteria"]["planner"]["what"] == "code-planner-fish's own plan."
    assert q["criteria"]["pt-raid"]["what"].startswith("a PT boat hunts")
    answer = json.loads(r.content[0].text)
    assert answer["arm"] == "pt-raid" and answer["reason"].startswith("Jev: pt-raid 0.70")
    assert call_cost(r.usage, "typesafe/jev-1.13") == 2e-05
