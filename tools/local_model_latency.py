"""How fast a local Ollama model makes one Utopia round decision (Phase A, PLAN.md section 11).

Sends the Haiku strategist's real rules prompt and a round-1 state message to Ollama's
chat API with the plan's JSON schema, a few times, and prints latency and whether the
answer parsed. No API cost.

    uv run python tools/local_model_latency.py qwen3.6:35b-a3b qwen3:4b
"""

import json
import sys
import time
import urllib.request

sys.path.insert(0, "tests")
from test_agents import state  # noqa: E402

from agentic_utopia.agents.base import Observation  # noqa: E402
from agentic_utopia.agents.haiku import round_message  # noqa: E402
from agentic_utopia.agents.haiku_prompt import PLAN_SCHEMA, SYSTEM_PROMPT  # noqa: E402

TRIES = 3


def ask(model: str, message: str) -> tuple[float, dict | None, int]:
    body = {"model": model, "stream": False, "format": PLAN_SCHEMA, "think": True,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": message}]}
    req = urllib.request.Request("http://localhost:11434/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=600) as r:
        out = json.loads(r.read())
    dt = time.monotonic() - t0
    try:
        plan = json.loads(out["message"]["content"])
    except (KeyError, json.JSONDecodeError):
        plan = None
    return dt, plan, out.get("eval_count", 0)


def main() -> None:
    obs = Observation(1000, "L", 1, 10, 30, 28, state())
    message = round_message(obs, ("factory", "crops", "crops"), 528, 12, [])
    for model in sys.argv[1:]:
        print(f"== {model}", flush=True)
        for i in range(TRIES):
            dt, plan, tokens = ask(model, message)
            print(f"  try {i + 1}: {dt:5.1f} s, {tokens} tokens out, plan {plan}", flush=True)


if __name__ == "__main__":
    main()
