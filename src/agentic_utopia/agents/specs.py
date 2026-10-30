"""Agent specs: a built-in name, optionally with memory switches and a local model.

    haiku-memory-2-fa                                 every kind of memory, Claude Haiku 5.5
    haiku-memory-2-fa[facts,rules]                    only those kinds of memory
    haiku-memory-2-fa[]                               no memory (a summary of its last 4 rounds)
    haiku-memory-2-fa[conversation]@ollama:qwen3.6:35b-a3b    on a local model
    haiku-memory-2@claude:claude-sonnet-5-5           on another Claude model
    claude-strategy-memory-recall@openrouter:liquid/lfm-2.5-24b-a2b   on a model through OpenRouter
    claude-strategy-memory-recall@jev:typesafe/jev-1.13               on Jev (choice answers only)

Switches (agents/haiku_memory2.py, SWITCHES) apply to the haiku-memory-2 agents. Each
spec with switches or a local model keeps its own memory folder, named after the spec,
so arms never share memory. UTOPIA_MEMORY_COPY=N adds "-copyN" to the folder, so
several copies of one arm can learn side by side (PLAN.md section 11).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..config import PROJECT_ROOT

SPEC = re.compile(r"^(?P<base>[a-z0-9-]+)(?:\[(?P<switches>[a-z,]*)\])?(?:@(?P<provider>ollama|claude|openrouter|jev):(?P<model>.+))?$")


def parse(spec: str) -> tuple[str, str | None, str | None] | None:
    """(base, switches text or None, model or None), or None if it isn't this form.
    A local model is "ollama:<model>", another Claude model "claude:<model>", a model on
    OpenRouter "openrouter:<model>" and Jev "jev:<model>" (agents/openrouter.py)."""
    m = SPEC.match(spec)
    return (m["base"], m["switches"], m["model"] and f"{m['provider']}:{m['model']}") if m else None


def is_extended(spec: str) -> bool:
    """A spec that needs this module: switches or a local model on a built-in agent."""
    from .baselines import REGISTRY

    p = parse(spec)
    return bool(p and p[0] in REGISTRY and (p[1] is not None or p[2] is not None))


def memory_folder(spec: str) -> Path:
    copy = os.environ.get("UTOPIA_MEMORY_COPY")
    name = re.sub(r"[^A-Za-z0-9_.,\[\]@-]+", "-", spec) + (f"-copy{copy}" if copy else "")
    return PROJECT_ROOT / "agent_memory" / name


def build(spec: str):
    """The agent a spec names."""
    from .baselines import REGISTRY
    from .haiku_memory2 import HaikuMemory2, parse_switches
    from .ollama import OllamaClient

    base, switches, model = parse(spec)
    cls = REGISTRY[base]
    kwargs = {}
    provider, model = model.split(":", 1) if model else (None, None)
    if provider == "ollama":
        kwargs["client"] = OllamaClient(model)
    elif provider in ("openrouter", "jev"):
        from .openrouter import JevClient, OpenRouterClient

        kwargs["client"] = (OpenRouterClient if provider == "openrouter" else JevClient)(model)
    if switches is not None:
        if not issubclass(cls, HaikuMemory2):
            raise ValueError(f"memory switches only apply to the haiku-memory-2 agents, not {base!r}")
        kwargs["switches"] = parse_switches(switches)
    if "memory" in base:
        kwargs["memory_dir"] = memory_folder(spec)
    agent = cls(**kwargs)
    if model is not None:
        agent.MODEL = model
    return agent
