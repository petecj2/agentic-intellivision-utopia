# Local Atlas Agent Engine memory stack

Backs the `haiku-memory-3` agent (src/agentic_utopia/agents/haiku_memory3.py).
`project-config.yaml` is a memory-only project made with
`agentengine create --memory-only`, set to extract with claude-haiku-5-5 and with
taxonomic extraction off (it failed every time with that model).

```
cd agentengine-memory
agentengine dev up --headless          # MongoDB, memory-server, oe proxy in Docker; prints the oe URL
cd ..
AGENTIC_MEMORY_BASE_URL=http://localhost:<oe-port> \
  uv run --extra agentengine utopia-agent series haiku-memory-3 code-planner --seeds 10 --first-seed 500
```

The oe port changes on every `dev up`. Keys come from `agentengine-memory/.env`
(gitignored): `VOYAGE_API_KEY` for embeddings, and `LLM_API_KEY` (the Anthropic key)
for background extraction, which is billed to that key. `UTOPIA_AE_USER` picks the
memory scope; a new value starts empty. `agentengine dev clean` deletes everything.

## Custom memory type: decision_impact

`project-config.yaml` declares a custom type, `decision_impact`, for the
decision-impact memory (PLAN.md §11): records of what a decision or a run of decisions
led to, tagged by situation (`game_length`, `phase`, `census_band`, `schools_gap`,
`kind`, `choice`, `source`). Retrieval filters exactly on tags, then ranks by text
similarity, so it finds records for the same situation, not the same wording.

- **Declarations are create-only.** A type and its tags can't be changed once the
  server has made them.
- **Picking up a config change:** `agentengine dev up` alone keeps the running
  containers; `agentengine dev stop`, then `agentengine dev up --headless`, recreates
  them with the new config. Data stays in the MongoDB volume (`dev clean` deletes it).
- **Local workaround (SDK 0.11.9):** `Memory.save` / `Memory.retrieve` don't send a
  `user_id` for custom types, and locally nothing adds one (the cloud gateway does),
  so the server rejects them. Post to `/api/v1/memory/types/decision_impact` (and
  `.../retrieve`) through the SDK's own transport with `user_id` in the body.
  Checked 2026-10-20: saved, embedded, and retrieved with tag filters (a 30-round
  middle-game filter returned only that record; a 10-round filter only the other).
- **Local retrieval isn't scoped by user.** A retrieve under a scope with no records
  still returned every `decision_impact` record, so `ImpactStore` keeps only its own
  scope's results. There is no SDK delete for custom types; locally, delete in MongoDB:
  `docker exec agentengine-memory-mongodb-1 mongosh --quiet mdb_memory_<project> --eval
  'db.decision_impact.deleteMany({user_id: "<scope>"})'`.

## Custom memory type: strategy_ledger

The opponent-conditioned strategy ledger of `claude-strategy-memory-opp`
(src/agentic_utopia/agents/opponent_memory.py; AGENTS.md): one record per strategy
decision, tagged `scope`, `point`, `arm`, `opponent`, `fishes`, `answers_raid`, `seat`,
with the decision's value in `contextual_metadata`. Same workarounds as
decision_impact (`user_id` in the body; local retrieval unscoped, so `scope` is also a
tag and is always filtered on). Added 2026-10-27 with `dev stop` and `dev up
--headless`: the oe port is now 55006, and decision_impact's 121 records survived.

