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
