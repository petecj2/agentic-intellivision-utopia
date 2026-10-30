"""Models through OpenRouter, behind the strategists' Anthropic client (PLAN.md section 12.1, the model league).

As ``ollama.py`` does for local models: every strategist talks to its model through
``self.client.messages.create(...)``, so another model needs only a client that takes
the same arguments and returns a response shaped like the Anthropic SDK's.

``OpenRouterClient`` is any chat model on OpenRouter (``@openrouter:<model>``), with the
JSON schema sent as a strict ``response_format``. Liquid's LFM2.5-24B-A2B reasons before
it answers, so it needs the strategists' generous ``max_tokens``.

``JevClient`` is TypeSafe's Jev (``@jev:<model>``), a decision model that writes no text:
it takes a state record and typed questions and returns a choice with probabilities.
Only a choice answer fits it, so it serves the strategy agents, whose answer is an arm
from an enum: the menu's arms become the options (what each does, from the message's
MENU lines), the rules prompt the instructions, and the whole message the state. Its
answer is returned as the JSON the agent expects, the probabilities as the reason.

Both read ``OPENROUTER_API_KEY`` and record OpenRouter's own cost for each call in
``usage.cost``, which ``haiku.call_cost`` uses when present.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

from .ollama import _text

CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"
TIMEOUT = 300
RETRIES = 3


def _post(url: str, body: dict) -> dict:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set")
    last: Exception | None = None
    for attempt in range(RETRIES + 1):
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:200]
            if exc.code < 500 and exc.code != 429:  # our mistake: it won't fix itself
                raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
            last = RuntimeError(f"HTTP {exc.code}: {detail}")
        except Exception as exc:  # timeout, connection reset
            last = exc
        if attempt < RETRIES:
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"no answer after {RETRIES + 1} attempts: {last}")


def _usage(inp: int, out: int, cost) -> SimpleNamespace:
    return SimpleNamespace(input_tokens=inp, output_tokens=out, cache_creation_input_tokens=0,
                           cache_read_input_tokens=0, cost=cost)


class OpenRouterClient:
    """Stands in for ``anthropic.Anthropic()`` with a chat model on OpenRouter."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.messages = self

    def create(self, *, system=None, messages, max_tokens=None, output_config=None, **_ignored):
        chat = []
        if system:
            chat.append({"role": "system", "content": system if isinstance(system, str) else _text(system)})
        chat += [{"role": m["role"], "content": _text(m["content"])} for m in messages]
        body = {"model": self.model, "messages": chat, "usage": {"include": True}}
        if max_tokens:
            body["max_tokens"] = max_tokens
        fmt = (output_config or {}).get("format")
        if fmt and fmt.get("type") == "json_schema":
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "answer", "strict": True, "schema": fmt["schema"]}}
        out = _post(CHAT_URL, body)
        choice = out["choices"][0]
        u = out.get("usage") or {}
        stop = "max_tokens" if choice.get("finish_reason") == "length" else "end_turn"
        return SimpleNamespace(stop_reason=stop, _request_id=out.get("id"),
                               usage=_usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0), u.get("cost")),
                               content=[SimpleNamespace(type="text", text=choice["message"].get("content") or "")])


MENU_LINE = re.compile(r"^- (?P<arm>[a-z0-9+-]+): (?P<what>.+)$")


class JevClient:
    """Stands in for ``anthropic.Anthropic()`` with Jev, for answers that are one choice from an enum."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.messages = self

    def create(self, *, system=None, messages, output_config=None, **_ignored):
        schema = ((output_config or {}).get("format") or {}).get("schema") or {}
        props = schema.get("properties") or {}
        field = next((k for k, v in props.items() if "enum" in v), None)
        if field is None:
            raise ValueError("Jev answers a choice: the schema needs a field with an enum")
        content = _text(messages[-1]["content"])
        what = {}
        for line in content.splitlines():
            m = MENU_LINE.match(line.strip())
            if m and m["arm"] in props[field]["enum"]:
                what[m["arm"]] = m["what"]
        question = {"type": "choice",
                    "instructions": {"task": system if isinstance(system, str) else _text(system or []),
                                     "evidence": "state.briefing is everything known at this decision: the menu, "
                                                 "the situation, and the past decisions most like this one with "
                                                 "what each was worth from that point to the end."},
                    "criteria": {a: {"what": what.get(a, a)} for a in props[field]["enum"]}}
        out = _post(DECISIONS_URL, {"model": self.model, "state": {"briefing": content}, "questions": {field: question}})
        ans = (out.get("answers") or {}).get(field) or {}
        if "choice" not in ans:
            raise RuntimeError(f"no choice in Jev's answer: {str(out)[:200]}")
        probs = ", ".join(f"{a} {p:.2f}" for a, p in sorted((ans.get("probabilities") or {}).items(), key=lambda kv: -kv[1]))
        text = {field: ans["choice"]}
        for k in props:
            if k != field:
                text[k] = f"Jev: {probs}; confidence {ans.get('confidence')}"
        u = out.get("usage") or {}
        return SimpleNamespace(stop_reason="end_turn", _request_id=out.get("id"),
                               usage=_usage(u.get("input_tokens", 0), u.get("output_tokens", 0), u.get("cost")),
                               content=[SimpleNamespace(type="text", text=json.dumps(text))])
