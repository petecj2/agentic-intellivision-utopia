"""Local models through Ollama, behind the strategists' Anthropic client (PLAN.md section 11).

The memory question needs the same agent on several models. Every LLM strategist
talks to its model through ``self.client.messages.create(...)``, so a local model
needs no new agent: ``OllamaClient`` takes the same arguments, sends them to Ollama's
chat API (http://localhost:11434), and returns a response shaped like the Anthropic
SDK's (``content`` blocks, ``stop_reason``, ``usage``). Any strategist, with or without
memory, then plays on a local model by spec::

    haiku-fa@ollama:qwen3.6:35b-a3b              plain, advised by code-planner-fish
    haiku-memory-2-fa@ollama:qwen3.6:35b-a3b     the same with memory-2's memory

A memory agent on a local model keeps its own memory folder (agent_memory/<spec>),
so models never share what they learned. Usage is recorded as local tokens, so the
logged API cost stays 0.
"""

from __future__ import annotations

import json
import os
import urllib.request
from types import SimpleNamespace


OLLAMA_URL = "http://localhost:11434/api/chat"
#: Context window to ask for: the rules prompt alone is about 3,100 tokens, and the
#: memory agents keep the whole game as one conversation. Ollama's default is far smaller.
NUM_CTX = 32768
#: Seconds to wait for one answer (a 4B model thinking took 90 s for a round). UTOPIA_OLLAMA_TIMEOUT
#: raises it: in the model league a dozen games ask two local models at once, and a decision
#: queued behind others took over 15 minutes.
TIMEOUT = int(os.environ.get("UTOPIA_OLLAMA_TIMEOUT", "900"))


def _text(content) -> str:
    """The text of a message's content: a string, or a list of blocks (dicts or SDK-like objects)."""
    if isinstance(content, str):
        return content
    parts = []
    for b in content:
        kind = b.get("type") if isinstance(b, dict) else getattr(b, "type", None)
        if kind == "text":
            parts.append(b["text"] if isinstance(b, dict) else b.text)
    return "\n\n".join(parts)


class OllamaClient:
    """Stands in for ``anthropic.Anthropic()``: ``client.messages.create(**same_kwargs)``."""

    def __init__(self, model: str, url: str = OLLAMA_URL) -> None:
        self.model, self.url = model, url
        self.messages = self

    def create(self, *, system=None, messages, max_tokens=None, output_config=None, **_ignored):
        chat = []
        if system:
            chat.append({"role": "system", "content": system if isinstance(system, str) else _text(system)})
        chat += [{"role": m["role"], "content": _text(m["content"])} for m in messages]
        body = {"model": self.model, "messages": chat, "stream": False, "think": True,
                "options": {"num_ctx": NUM_CTX}}
        fmt = (output_config or {}).get("format")
        if fmt and fmt.get("type") == "json_schema":
            body["format"] = fmt["schema"]
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            out = json.loads(r.read())
        stop = "max_tokens" if out.get("done_reason") == "length" else "end_turn"
        usage = SimpleNamespace(input_tokens=0, output_tokens=0, cache_creation_input_tokens=0,
                                cache_read_input_tokens=0, local_input_tokens=out.get("prompt_eval_count", 0),
                                local_output_tokens=out.get("eval_count", 0),
                                # the model's own time, reading the prompt and writing the answer, without
                                # the time the request waited for its turn (Ollama's durations are in ns)
                                local_model_s=(out.get("prompt_eval_duration", 0) + out.get("eval_duration", 0)) / 1e9)
        return SimpleNamespace(stop_reason=stop, usage=usage, _request_id=None,
                               content=[SimpleNamespace(type="text", text=out["message"]["content"])])


def parse_spec(spec: str) -> tuple[str, str] | None:
    """``agent@ollama:model`` -> (agent, model), else None. (Full spec syntax: agents/specs.py.)"""
    base, sep, model = spec.partition("@ollama:")
    return (base, model) if sep and base and model else None


def make_local(spec: str):
    """The strategist ``agent`` running on the local ``model`` (see agents/specs.py)."""
    from .specs import build

    return build(spec)
