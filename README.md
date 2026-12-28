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
- Eleven agents: code baselines, a look-ahead planner, and Claude Haiku strategists with
  five memory designs, including episodic recall over vector search (`src/agentic_utopia/agents/`).
  [AGENTS.md](AGENTS.md) describes each one.
- Tools for running matched, seeded series and reporting margins with 95% intervals (`tools/`).
- The memory records behind the paper's results (`agent_memory/`).

[PLAN.md](PLAN.md) is the build log: decisions, measurements and the experiments, in order.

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

## Credits

Utopia's scoring rules come from Joe Zbiciak's disassembly of the cartridge, as
summarised in [Utopia's Secrets Revealed](https://intellivisionrevolution.wordpress.com/2012/05/06/utopias-secrets-revealed/)
(Intellivision Revolution, 2012). They are used here as rules and numbers only, and
`game/economy.py` records where measurement against the running game corrected them.
No disassembly or ROM content is included.

## Licence

MIT. See [LICENSE](LICENSE). The game itself is not included.
