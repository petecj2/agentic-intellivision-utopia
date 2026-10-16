# Archived playbooks

- `haiku-memory-before-fishing-fix/`: the first memory experiment (2026-10-14, 10 games vs
  code-planner, seeds 400-420). Learned while the right seat's fishing boat couldn't leave
  its harbour (fixed in motor/water.py), so its fishing lessons are about that bug. Kept as
  the record of what the reflection learned and how it flip-flopped.
- `haiku-memory-3a-extraction-stalled/`: haiku-memory-3a's first 20-game series (10 x 30 s), during
  which Agent Engine never snapshotted the games (session IDs were reused across scopes), so no
  extraction ran.
- `haiku-memory-3a-30x60-timeout-bug/`: one 30 x 60 game whose rounds 19-27 bought nothing (the
  planner's suggestion outran the Haiku timeout and the fallback was empty; fixed). Its Agent Engine
  scope was deleted: its memories described the bug, not the game.
