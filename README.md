# agentic-intellivision-utopia

Agents that play Mattel Intellivision *Utopia* (1981) head to head in MAME, used to test
where a language model earns its place in a strategy game and what agent memory is worth.

This is one of the projects behind the white paper *Research code where it's fast. Models
where it's uncertain. Memory where it's repeatable.* (Utopia is the paper's strategy
game; see also [agentic-pac-man](https://github.com/petecj2/agentic-pac-man) and
[agentic-activision-enduro](https://github.com/petecj2/agentic-activision-enduro).)

## What's here

- A faithful model of Utopia's economy, checked against the running game (`src/agentic_utopia/game/`).
- A bridge that reads the game's RAM and presses its controller keys (`mame/bridge.lua`).
- The agents (`src/agentic_utopia/agents/`; `uv run utopia-agent agents` lists them all):
  - **Code baselines and planners:** a look-ahead `code-planner`, `code-planner-fish`
    (the planner plus fishing, the control the model strategists are measured against),
    and two opponents that answer a PT raid, `-wary` and `-noisy`.
  - **Claude Haiku 5.5 strategists** that choose a whole-game strategy at rounds 1, 11 and
    21 while code executes it, with memory switched on in different ways.
  - **The five memory designs of the paper's bake-off**, all on the same strategist:
    none, a pooled ledger (`claude-strategy-memory`), a ledger split by opponent (`-opp`),
    a ledger plus self-written rules (`-rules`), and episodic recall by vector search
    (`-recall`).
  - **Probes** (`probe-*`) that test one lever at a time, such as schools, rebels or a PT raid.
  - [AGENTS.md](AGENTS.md) describes each agent and its decision loop.
- Tools for matched, seeded series with 95% intervals (`tools/`), including the experiments
  behind the paper: `tools/bakeoff.py` (the memory bake-off), `tools/model_league.py` (four
  models reading one memory) and `tools/step_g.py` (the opponent-generalisation training).
- The memory records the experiments produced (`agent_memory/`), and the logs of the two
  final experiments, `runs/bakeoff-20261028` and `runs/league-20261030`. The other run
  folders are not included.

[PLAN.md](PLAN.md) is the build log: decisions, measurements and the experiments, in order.
Section 12 covers the bake-off and the league.

## Running it

You need:

- **MAME 0.289 or newer.**
- **An Intellivision Utopia ROM and the Intellivision system ROMs, supplied by you.**
  They are copyrighted and not included; put the `intv` system set in `roms/intv/` and the cartridge in `roms/` (git-ignored). `PLAN.md` shows the exact `mame intv -rompath roms -cart ...` call.
- **Python 3.13+ and [uv](https://docs.astral.sh/uv/).**
- For the model agents, an `ANTHROPIC_API_KEY` in a `.env` file (git-ignored). The memory
  experiments also use MongoDB Agent Engine and Voyage AI embeddings; the ledger designs
  can run on a plain file backend.

```
uv sync
uv run utopia-agent agents                               # list the agents
uv run utopia-agent play --left greedy --right fisher    # one match
uv run utopia-agent series code-planner-fish code-planner --seeds 10 --parallel 8
```

### Reproducing the bake-off and the league

These are long runs: the bake-off takes a day or more, and the league several hours. They
need a local Agent Engine (see `agentengine-memory/README.md`) and the `agentengine` extra
(`uv run --extra agentengine ...`), and each tool's docstring gives its exact command and
environment:

- `tools/bakeoff.py run OUT_DIR` trains and evaluates the five memory arms; `report OUT_DIR`
  prints the results.
- `tools/model_league.py run OUT_DIR` plays the four-model round robin against frozen
  copies of the bake-off's recall memory (`agent_memory/`). It needs Ollama serving
  `qwen3.6:35b-a3b` and `hf.co/LiquidAI/LFM2.5-24B-A2B-GGUF:Q8_0`, and `OPENROUTER_API_KEY`
  in `.env` for Jev.

API spend for each experiment is recorded in PLAN.md.

## Credits

Utopia's scoring rules come from Joe Zbiciak's disassembly of the cartridge, as
summarised in [Utopia's Secrets Revealed](https://intellivisionrevolution.wordpress.com/2012/05/06/utopias-secrets-revealed/)
(Intellivision Revolution, 2012). They are used here as rules and numbers only, and
`game/economy.py` records where measurement against the running game corrected them.
No disassembly or ROM content is included.

## Licence

MIT. See [LICENSE](LICENSE). The game itself is not included.
