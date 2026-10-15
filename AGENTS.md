# Agents

The policies that play Utopia: what each one does, how its decision loop works, and
how they differ. The code is in [`src/agentic_utopia/agents/`](src/agentic_utopia/agents/);
the steps that built them are in [PLAN.md](PLAN.md) §7.5–7.8.

```
uv run utopia-agent agents                                # list them
uv run utopia-agent play --left greedy --right fisher     # one match, live window
uv run utopia-agent series greedy fisher --seeds 5        # both seats, several seeds
```

All five agents here are **code-only baselines** (build step 6). LLM strategists
and a multi-round code planner are step 8 and not built yet.

---

## 1. How an agent plays

An agent never touches the controller. It sits on top of three layers built in
earlier steps:

| Layer | What it does | Where |
|---|---|---|
| **Agent** | Decides *what* to do next: buy this, take the boat, chase fish | `agents/` |
| **Commands** | Do one thing completely and confirm it in RAM: steer to a square, press the item key, press Enter, check the building appeared and the count rose | `motor/commands.py` |
| **Bridge** | Raw inputs to MAME (disc direction, key presses) and RAM back, every frame | `mame/` |

### The loop

Every frame of a round, for each island, the match runner (`play.py`) does this:

```mermaid
flowchart TD
    A[Frame arrives with RAM] --> B[Decode the game state]
    B --> C{Is this side's<br/>command queue idle?}
    C -- no --> D[Step the running command:<br/>it sends this frame's inputs]
    C -- yes --> E["agent.act(observation)"]
    E -- a command --> F[Queue it] --> D
    E -- None --> G[Nothing this frame,<br/>ask again next frame]
    D --> H[Finished commands go back<br/>to the agent via on_result]
```

So an agent is **asked again every frame it has nothing running**, and **never
while a command is running**. A long behaviour, such as chasing fish, is one
long-running command with a stop condition, so no agent needs to steer frame by
frame.

Between rounds and during setup the runner doesn't ask agents anything: the game
ignores input during the end-of-round pause. A command that is mid-way when a round
ends simply carries on when the next round starts.

### What an agent sees

`agent.act` gets an `Observation`:

| Field | Meaning |
|---|---|
| `side` | `"L"` (left island, player 1) or `"R"` |
| `round`, `rounds_total`, `seconds_per_round`, `timer` | where the game is; `timer` is seconds left in this round |
| `state` | the whole decoded game: both players' gold, census, scores and building counts; every square of both islands; anchored boats with owners; clouds, storms, pirates, fish; both cursors |
| `me`, `opponent` | shortcuts to the two players |

Agents currently see **everything in RAM**, including the opponent's gold and score,
which a human player only sees by pressing side buttons. Whether to hide that is an
open question for step 8.

### What an agent can do

Each of these is a command that checks its own preconditions first and reports
`succeeded` or `failed` with a reason (PLAN.md §7.5):

| Command | Does |
|---|---|
| `Build(item, square)` | steer the cursor to the square, press the item key, press Enter; succeeds when the count rises and the square shows the building |
| `Launch(kind)` | press 9 (fishing boat) or 8 (PT boat), then Enter; the boat appears in the harbour |
| `BuyRebels()` | press 7, then Enter; rebels land on a random square of the opponent's island |
| `TakeBoat(cell)` | steer the cursor onto an anchored boat and press 0 to take control |
| `Anchor()` | press 0 to let go of the boat (steers it up off the status line first if needed) |
| `SteerTo(x, y)` | move the cursor, or the boat it carries, to a point |
| `ChaseFish(stop=…)` | follow the nearest school of fish, stop alongside it, flee pirates; ends when `stop(state)` is true or the boat is lost |

A precheck failure (not enough gold, an occupied square, a full harbour) presses
nothing at all.

---

## 2. Shared behaviour

These apply to every agent unless its section says otherwise:

- **Build on the free square nearest the cursor.** Steering is most of a build's
  time (1.4–2.8 s for a build), so the nearest square is the fastest one. Random-buyer
  is the exception: it picks a random free square.
- **Don't start a purchase in the last 3 seconds of a round.** It would finish after
  the round is scored. (`LATE = 3`)
- **A boat is launched only if the harbour is empty.** Any boat sitting there,
  either side's, blocks it. (The `Launch` command itself would allow a PT boat onto an
  opponent's fishing boat, which sinks it, but no agent uses that.)
- **No agent steers a PT boat, and only the fisher ever takes a boat out.** Every
  other boat stays where it was launched, in the harbour. A fishing boat there still
  feeds people and earns its 1 gold a round, but never fishes.
- **A list agent's position advances when a purchase is issued, not when it
  succeeds.** If a build fails, that item is skipped. (Failures are rare: greedy made
  50 purchases with none in the 30-round game.)

---

## 3. The agents

Weakest first, roughly. Section 4 has the evidence.

### idle

**Never acts.** `act` always returns `None`.

It is the floor every other agent must beat. With nothing built, every round scores
0, and a round under 30 breeds a rebel, so an idle island fills with rebels round
after round.

### random-buyer

**About once every two seconds, buys a random affordable thing on a random square.**

```mermaid
flowchart TD
    A[Asked] --> B{"3 s or less left,<br/>or the 1-in-120 roll fails?"}
    B -- yes --> N[Nothing]
    B -- no --> C[List every item it can afford<br/>from all nine, rebels and PT boats included]
    C --> D{Any?}
    D -- no --> N
    D -- yes --> E[Pick one at random]
    E --> F{What is it?}
    F -- building --> G[Build on a random free square]
    F -- boat --> H[Launch, if the harbour is free]
    F -- rebels --> I[Buy rebels for the opponent's island]
```

- The 1-in-120 chance is rolled **per frame while idle**, so at 60 frames a second it
  buys about every 2 seconds whenever it has gold.
- Its random generator is seeded from the match seed and its side, so a given match
  is reproducible.
- It is the **only agent that ever buys rebels or PT boats**, and only by chance.
- **Weakness:** a PT boat it launches never leaves the harbour, so from then on it
  can never launch a fishing boat. Random squares also mean slower builds.

### fixed-build-order

**Works through a fixed list based on the manual's tips, waiting until it can afford
each item.**

Opening (14 items), then a 6-item tail that repeats for the rest of the game:

```
housing, fishing boat, factory, crops, crops, factory, school,
housing, crops, hospital, factory, hospital, housing, hospital
then forever: crops, hospital, housing, factory, school, crops
```

```mermaid
flowchart TD
    A[Asked] --> B{3 s or less left?}
    B -- yes --> N[Nothing]
    B -- no --> C[Next item on the list]
    C --> D{"A boat, with the<br/>harbour taken?"}
    D -- yes --> S[Skip it, move to the next item] --> N
    D -- no --> E{Can afford it<br/>and has a free square?}
    E -- no --> N2[Wait: ask again next frame]
    E -- yes --> F[Buy it on the nearest free square,<br/>move to the next item]
```

- It **waits** rather than skipping an item it can't afford yet. That's its defining
  trait, and its main weakness: housing plus a fishing boat in round 1 leaves 15 gold
  and an income of about 11 a round, so it waits rounds for each 40-gold factory. It
  bought only 7 items in a 10-round game.
- It never looks at the score or the opponent.

### fisher

**Keeps one fishing boat chasing schools of fish, and builds between catches.**

Its build list (repeating): housing, crops, crops, housing, school, factory,
hospital, crops.

```mermaid
flowchart TD
    A[Asked] --> B{Steering its<br/>fishing boat?}
    B -- yes --> C{"Can afford the next building<br/>(and a free square exists),<br/>more than 3 s left, and no fish<br/>right alongside?"}
    C -- yes --> D[Anchor the boat]
    C -- no --> E["ChaseFish until it can afford the<br/>next building and no fish is alongside"]
    B -- no --> F{Cursor mid-sinking?}
    F -- yes --> N[Nothing: wait for the cursor]
    F -- no --> G{Owns an anchored<br/>fishing boat?}
    G -- no --> H["Launch one (the first,<br/>or a replacement)"]
    G -- yes --> I{"Can afford the next building,<br/>more than 3 s left?"}
    I -- yes --> J[Build it on the nearest free square]
    I -- no --> K[Take the boat back out]
```

- **Fishing pays about 1 gold every 2.6 seconds** while the boat sits alongside a
  school (measured, PLAN.md §7.7; the manual says 1 a second).
- `ChaseFish` aims 3 pixels left of the nearest school, stops within 2.5 pixels,
  **runs from any pirate within 20 pixels**, and won't aim below row 10, where a boat
  can't be anchored.
- "Fish alongside" means a school within 6 pixels of the boat: the fisher never
  leaves a catch to go and build.
- **A pirate that reaches the boat sinks it.** The fisher then buys a replacement
  (25 gold) as soon as it can.
- **Weakness:** its housing and hospital keep its population growing, which makes
  every point of score harder to earn (each part of the score is divided by the
  population in hundreds). In the 30-round game its census reached 2,478 and its
  round scores stayed in the 50s and 60s.

### greedy

**Buys whatever raises this round's predicted score the most, using the economy
model.**

```mermaid
flowchart TD
    A[Asked] --> B{3 s or less left?}
    B -- yes --> N[Nothing]
    B -- no --> C["Score the island as it stands with the<br/>step 5 model: base = round score<br/>at next round's population"]
    C --> D["For each building it can afford and place,<br/>and a fishing boat if the harbour is free:<br/>gain = score with it added − base"]
    D --> E{Best gain above 0?}
    E -- no --> N2[Nothing: save the gold]
    E -- yes --> F["Buy the item with the biggest gain<br/>(ties: the cheaper one)"]
```

- It uses the same formulas as the game (`game/economy.py`, checked exact on 353 of
  360 real rounds): housing, GDP and food are each worth up to 30 and divided by the
  population in hundreds, plus 1 point per school or hospital.
- Typical opening: a fishing boat (food plus 1 gold of GDP: about 18 points), then
  housing or crops for the rest of the food and housing points.
- It **never saves up for later**: only this round's score counts. Once every part of
  the score is capped, nothing has a positive gain, so it stops buying and the gold
  piles up (373 unspent by the end of the 30-round game).
- It never buys forts (they add no score), rebels or PT boats.
- It **stumbled onto population control**: schools score a point each and lower
  fertility, so its population stalled near 1,700, every point got cheaper, and it
  scored the maximum 100 in each of the last 6 rounds of the 30-round game.
- **Weakness:** it ignores the future (crops expiring, saving for a factory),
  ignores the opponent, and leaves its fishing boat in the harbour.

---

## 4. Side by side

| | idle | random-buyer | fixed-build-order | fisher | greedy |
|---|---|---|---|---|---|
| **Decides by** | nothing | dice | a fixed list | a state machine around one boat | the economy model, one round ahead |
| **When it buys** | never | ~every 2 s, if any gold | as soon as the next item is affordable | between catches | whenever something raises this round's score |
| **Where it builds** | — | a random free square | nearest free square | nearest free square | nearest free square |
| **Looks at the score** | no | no | no | no | yes |
| **Saves gold on purpose** | — | no | yes (waits for the next item) | yes (waits for the next item) | no (saves only when nothing helps) |
| **Fishes** | no | no | no | yes | no |
| **Uses rebels or PT boats** | no | by chance | no | no | no |
| **Looks at the opponent** | no | no | no | no | no |
| **Main weakness** | everything | random, and can block its own harbour | slow, rigid | grows its population | short-sighted |

---

## 5. How they do

**First matches** (10 rounds × 30 s, seed 400, one game each, lockstep; PLAN.md §7.7):

| Left | Right | Score |
|---|---|---|
| greedy | idle | 486–0 |
| random-buyer | idle | 436–0 |
| fixed-build-order | idle | 413–0 |
| fisher | idle | 466–0 |
| random-buyer | fixed-build-order | 444–377 |
| fixed-build-order | fisher | 399–467 |
| fisher | greedy | 513–493 |
| greedy | fixed-build-order | 490–361 |
| random-buyer | greedy | 391–490 |
| fisher | random-buyer | 490–441 |

**Greedy vs fisher series** (5 seeds × both seats, 10 × 30 s; PLAN.md §7.8): greedy
won **8–2**, by +69 points a game on average (95% interval +25 to +113). The left
seat won 7 of the 10 games, an early sign that the left island is favoured.

**Showcase game** (30 rounds × 60 s): greedy beat fisher **2,131–1,594**. Round by
round in the [graph page](https://claude.ai/artifact/69ttoexCu8jbFzZGRAFxUj).

**What this does and doesn't show.** Every agent beats idle, and greedy is the
strongest so far. Apart from greedy vs fisher, each pairing is **one game on one seed
and one seat**, so the middle of the order (random-buyer, fixed-build-order, fisher)
isn't settled. A proper ranking with confidence intervals is step 9.

---

## 6. Adding an agent

1. Subclass `Agent` (`agents/base.py`): set `name`, implement `act(obs)` to return a
   command or `None`, and optionally `reset(...)` and `on_result(command)`.
2. Add it to `REGISTRY` in `agents/baselines.py` (or a new module, imported there).
3. Give it decision tests from hand-built states, as in `tests/test_agents.py`.
4. Try it: `utopia-agent play --left <name> --right greedy`, then a `series`.
