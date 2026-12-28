# Agents

The policies that play Utopia: what each one does, how its decision loop works, and
how they differ. The code is in [`src/agentic_utopia/agents/`](src/agentic_utopia/agents/);
the steps that built them are in [PLAN.md](PLAN.md) §7.5–7.10; what they were used to test, whether memory helps whatever the model, is in [PLAN.md](PLAN.md) §11; the current plan, an agent that learns to beat code-planner-fish, is §12.

```
uv run utopia-agent agents                                # list them
uv run utopia-agent play --left greedy --right fisher     # one match, live window
uv run utopia-agent series greedy fisher --seeds 5        # both seats, several seeds
uv run utopia-agent series code-planner-fish code-planner --seeds 10 --parallel 8   # 8 games at once
```

(`--parallel` is refused for the memory agents: their games share a folder and must
run in order.)

Eleven agents are described in this overview (the strategy-memory agents are at the end of
section 3, and the probes and the `-wary` and `-noisy` opponents are in PLAN.md §12): five code **baselines** (build step 6); the **code-planner** (step
8a), which looks ahead to the end of the game and is the comparison point for the LLM
strategists; **code-planner-fish**, the code-planner plus fishing, which tests whether
an LLM adds anything beyond fishing; and four LLM strategists built on Claude Haiku 5.5 (step 8b): **haiku**;
**haiku-memory**, which also remembers within a game and keeps a playbook of lessons
across games; **haiku-memory-2**, which splits that memory into measured facts,
its own rules and similar past rounds; and **haiku-memory-3**, the same design with
its memory in MongoDB Atlas Agent Engine. Then, for the memory experiment (PLAN.md §11):
**haiku-memory-4**, haiku-memory-2's memory plus what decisions led to (the
decision-impact memory, from Agent Engine); the `-fa` variants of haiku and
haiku-memory-2, advised by code-planner-fish; and **code-planner-fish-memory**, memory
with no model. Any of them, or an agent written in another language, can also play from
another process (section 6).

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

**By default agents get a player's-eye view** (`--view player`): everything on
screen (both islands, boats, fish, pirates, clouds, the clock, and both players'
gold, which the status line always shows) plus their **own** score, last round's
score and census, which a player gets from the side buttons, and the opponent's last
round's score and total, which every end-of-round SCORES and TOTALS screen shows for
both players. The opponent's census, building counts and selected item are blanked.
`--view full` shows agents everything decoded from RAM instead.

For every agent so far the two views give **identical games** (planner vs greedy:
690/690 RAM checkpoints; fisher vs random-buyer: 706/706): none of them reads the
opponent's hidden numbers. The motor commands always see everything, since they are
the player's hands and eyes confirming a building appeared, not decisions.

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
| `ChaseFish(stop=…)` | sail round the islands to the school of fish nearest by water, stop alongside it, flee pirates; ends when `stop(state)` is true or the boat is lost |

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

Weakest first, roughly. Section 5 has the evidence.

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
- `ChaseFish` aims 3 pixels left of the school **nearest by water**, stops within
  2.5 pixels, **runs from any pirate within 20 pixels** (never into land), and won't
  aim past the edges of the sea or below row 10, where a boat can't be anchored.
- **It sails round the islands** (`motor/water.py`: straight if the line is clear of
  land, otherwise the shortest path over water cells). Until step 8b it steered
  straight at the fish, and the right island's harbour opens only upwards and along
  the screen edge: from the right seat, a boat aimed at fish to its lower left pushed
  into the coast and never left. Measured with a probe fishing whole rounds from the
  right seat, seed 400: 0 gold in 6 rounds before, 54 after. Over 160 probe rounds
  (both seats, 4 seeds), a boat out for a whole 30-second round now averages **4.5
  gold** (0 to 11): schools wander, drift to the edges and come back, and pirates
  chase the boat off.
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

### code-planner

(Called `planner` until step 8b; renamed so it reads clearly beside the LLM strategists.)

**At each round start, buys the set of purchases that maximises its predicted
total score for the rest of the game.**

```mermaid
flowchart TD
    A[Asked] --> B{First time asked<br/>this round?}
    B -- no --> Q
    B -- yes --> C["Read its island into the simulator:<br/>buildings, crops, rebels, gold, population"]
    C --> D["List every set of up to 5 purchases it can afford,<br/>buying nothing included"]
    D --> E["For each set: simulate the rest of the game<br/>with the planner itself choosing later rounds"]
    E --> F["Keep the set with the highest simulated total<br/>(ties: fewer, then cheaper items)"]
    F --> Q{"Purchases left in this round's queue,<br/>more than 3 s left?"}
    Q -- yes --> G["Buy the next one, most expensive first,<br/>on the nearest free square"]
    Q -- no --> N[Nothing until next round]
```

- **It plays the whole game, not the round.** A purchase is worth everything it
  enables later, so the planner invests when it pays, **saves** when a bigger buy
  next round is worth more, and stops investing near the end.
- **Two levels deep.** Each candidate set is valued by simulating the later rounds
  with the planner choosing them, one level shallower (rollout planning). With greedy
  choosing the later rounds instead, it barely beat greedy in simulation (490 vs
  488), because greedy never saves. At two levels it scored 528, and found a plan
  greedy can't: save in round 3 for a second house in round 4, use crops for food,
  and keep the population low.
- **The simulator is the step 5 economy model** (income exact, population within one
  person, score exact on 353 of 360 rounds), plus two things measured for it:
  - **Crops die at random.** A third die at the end of their first round, the rest
    mostly within 3–5 rounds (27 crops over 3 seeds). The simulator tracks crops by
    age as expected counts on that survival curve.
  - A predicted rebellion adds a rebel on a free square.
- **It re-plans every round** from the real state, so the simulator's mistakes don't
  pile up.
- **Speed:** at most 0.6 s per decision in a 10-round game. Two levels get slow for
  long games (minutes per decision at 30 rounds), so it plans two levels deep only
  in the last 12 rounds and one level before that.
- Like greedy, it never fishes, buys rebels or PT boats, or looks at the opponent.
- **Weakness:** it is only as good as the simulator. It ignores fishing and rain
  income, treats the opponent as absent, and plans for average crop survival rather
  than the actual dice.

### code-planner-fish

**The code-planner, plus fishing: it plans with the fishing gold it expects, and
fishes for the rest of every round after its purchases.**

```mermaid
flowchart TD
    A[Asked] --> B{"First time asked this round?"}
    B -- yes --> C{"Steering its boat<br/>from last round?"}
    C -- yes --> AN[Anchor it first]
    C -- no --> D["Plan as the code-planner, with fishing gold<br/>added to income and GDP in every<br/>simulated round it owns a boat"]
    B -- no --> Q
    D --> Q{"Purchases left,<br/>more than 3 s on the clock?"}
    Q -- yes --> G[Buy the next one on the nearest free square]
    Q -- no --> F{"Fished yet this round?"}
    F -- yes --> N[Nothing until next round]
    F -- no --> H{"Owns an anchored boat?"}
    H -- yes --> T["Take it out, ChaseFish until<br/>4 s before the round ends"]
    H -- no --> N
```

- **Why it exists:** Haiku's lead over the code-planner comes from fishing, the one
  thing the code-planner never does. This is the code-only version of that edge,
  so an LLM strategist has to beat it to show it adds strategy, not just a boat.
- **Fishing gold it expects:** 0.21 gold a second for the round's length less 8 s
  (buying and sailing out): **4.6 a round** at 30 s and **10.9** at 60 s, from
  haiku-memory-2's measured facts (4.9 and 10.5 a round fished). The game counts
  fishing gold as GDP as well as gold, and so does the simulator.
- Its fishing is the Haiku strategists' fishing: the same `TakeBoat` and `ChaseFish`
  after the purchases. A boat a pirate sinks is gone until a later plan rebuys it.
- With no fishing gold the simulator is the code-planner's exactly: the code-planner
  replayed the same game as before the change (seed 400 against greedy, every RAM
  checkpoint and all 156 inputs).
- No rebels, no PT boats; it still ignores the opponent.
- **Results** (PLAN.md §7.12): against the code-planner **14–6, +24.4 a game** at
  10 × 30 s (interval +8.1 to +40.7) and **8–2, +51.8** at 30 × 60 s (median +126,
  interval −100 to +203). That is plain haiku's margin or better, with no LLM.
- **code-planner-fish-wary** is code-planner-fish that answers a PT raid: while the
  opponent has a PT boat on the water it buys no fishing boats, and its boat runs from
  the PT boat while fishing (`ChaseFish(flee_pt=True)`); once the PT boat is gone it
  plays as code-planner-fish. Still deterministic. It exists because code-planner-fish
  rebuys a sunk boat every round, which probe-pt-raid exploits for +599 a game
  (PLAN.md §12.1), and a person wouldn't; it is the first opponent for step G.
- **code-planner-fish-noisy** is code-planner-fish-wary that doesn't always find the best
  plan: in 30% of rounds it buys one of its 5 next-best sets instead, at random (seeded
  by the match seed and side, so a game replays). A stand-in for an opponent who plays
  well but not exactly; step G evaluates against it, never trains on it.
- **code-planner-fish-memory** is the same agent learning its fishing numbers (gold a
  second, seconds out, boats lost) from its own past games, kept in
  `agent_memory/code-planner-fish-memory/`: memory with no model (PLAN.md §11.1).
- **Weakness:** it plans on an average catch, not the fish and pirates actually on
  the screen, and it doesn't count the boats pirates sink. Pirates decide its games:
  +62 a game when its first boat survived, +4 when it had to rebuy, and its one big
  loss (−578 at 30 × 60) spent 200 gold on 8 boats instead of schools.

### haiku

**Once a round, Claude Haiku 5.5 decides the plan: what to buy, whether to send
rebels, and whether to fish, with the code-planner's suggestion as advice.**

```mermaid
flowchart TD
    A[Asked] --> B{First time asked<br/>this round?}
    B -- yes --> C{"Steering a fishing boat<br/>from last round?"}
    C -- yes --> AN[Anchor it first]
    C -- no --> D
    AN --> D["In the background: get the code-planner's<br/>suggestion, then ask Haiku for this round's plan"]
    B -- no --> W
    D --> W{Answer back?}
    W -- "not yet (realtime)" --> N[Nothing: the clock keeps running]
    W -- "failed or too slow" --> FB[Use the code-planner's suggestion]
    W -- yes --> Q["Queue the plan: purchases in Haiku's order,<br/>then rebels, then fishing"]
    FB --> Q
    Q --> X{"Anything left,<br/>more than 3 s on the clock?"}
    X -- yes --> Y["Do the next item: buy on the nearest free square,<br/>send rebels, or take the boat out and chase fish"]
    X -- no --> N2[Nothing until next round]
```

- **What it's told:** a long rules prompt (cached; about 3,100 tokens) with the exact
  formulas, what each purchase is worth, crops, fishing, rebellion and timing, plus a
  short state summary each round: its own gold, census and scores, both islands, the
  opponent's gold, its last few rounds, and the code-planner's suggestion with the
  final total it predicts.
- **What it sees:** the player's-eye view: the opponent's gold, scores and island, not their census.
- **What it answers:** JSON (structured output): an ordered `buy` list, `rebels`
  (0–2), `fish` (true/false) and a one-line `reason` shown in the logs.
- **Its edge over the code-planner:** fishing (4–5 gold in a 30-second round on
  average, about 4 GDP points at census 1,000, plus the gold to spend) and rebels,
  neither of which the code-planner uses. In practice it is **fishing alone**:
  code-planner-fish, which fishes but has no LLM, does as well (PLAN.md §7.12). (The prompt said 11 gold a round until the
  fishing fix; measured, fishing from the right seat earned almost nothing then.) PT boats aren't available to it yet.
- **Timing is real.** It decides in a background thread: in realtime its seat does
  nothing until the answer arrives (4 s on average in its first game), but it never
  holds up the other seat. In lockstep the game waits for it.
- **Failure is safe:** an API error, a refusal, an unusable answer, or in realtime no
  answer within 25 s of asking Haiku, falls back to the code-planner's suggestion for
  that round, logged. The suggestion is worked out first and kept, and the 25 s count
  only the Haiku call; in lockstep there is no limit. (Until step 8b the limit covered
  the planner too: in the last 12 rounds of a 30-round game the planner alone took
  longer, and the fallback was an empty plan, so rounds 19-27 bought nothing.)
- **Cost:** about $0.004 for a 10-round game.
- **Weakness:** it mostly follows the code-planner's suggestion, so it inherits its
  economy, and its departures can be worse as well as better. Thinking time costs
  game time in realtime.

### haiku-memory

**The haiku strategist with memory: each game is one continuing conversation, and
after every game it rewrites a playbook of lessons that it reads before the next.**

```mermaid
flowchart TD
    A[Game starts] --> B["Load the playbook<br/>(agent_memory/haiku-memory/playbook.md)<br/>into the system prompt, after the rules"]
    B --> C["Each round: the round's state joins the same<br/>conversation, after every earlier round's<br/>question and Haiku's full answer"]
    C --> D["Haiku plans the round, seeing its own<br/>past plans and how they scored"]
    D --> E[Carried out exactly as haiku's plan]
    E --> F{Game over?}
    F -- no --> C
    F -- yes --> G["Code records the game in games.jsonl:<br/>seat, margin, fishing gold a round fished,<br/>rounds departing from the planner"]
    G --> H["Reflection call: rules + playbook +<br/>every game's line with totals +<br/>its recent changes + this game in detail"]
    H --> I["Save the new playbook; keep the old<br/>one in history/ and log what changed"]
```

- **Within a game:** one append-only conversation, cached, so round 10 sees rounds
  1–9: what it planned, why, and the scores that followed. Nothing earlier is ever
  edited, which keeps the cache valid.
- **Across games:** the playbook, at most 500 words, loaded as a second cached system
  block. Every version is kept in `history/vNNN.md` with the result of the game that
  produced it, and `changes.md` logs what changed and why. The files are in the
  project, so they can be read, diffed and committed.
- **What the reflection sees:** for every round of the game just played, its plan and
  reason, what was actually bought, how long it fished and **how much gold fishing
  really earned** (worked out from its gold, not from its own claims), its score and
  the opponent's, and what the code-planner suggested. Plus a ledger of every game
  with this playbook, one line each with totals (by seat, fishing gold per round
  fished, margin when it departs from the planner more or less often), computed by
  code.
- **Weighing evidence:** the reflection must weigh all its games, change a lesson
  only when the record across games supports it, not flip-flop on its recent
  changes, and tag every lesson with its evidence, e.g. "[6 games: fishing averaged
  4.2 gold a round fished]". This came out of the first experiment, whose playbook
  rewrote itself after every single game (fishing became the default at v6 and was
  demoted at v8).
- **Games that share a playbook run one after another**, never in parallel, so they
  don't race on the file. `UTOPIA_HAIKU_MEMORY_DIR` points it at another folder.
- **A failed reflection keeps the old playbook**; the game still goes in the ledger.
- **Cost:** about $0.005 a 10-round game, the reflection included.
- **Weakness:** what it learns is only as good as its evidence. Ten games of random
  fish, pirates and storms say little, and a wrong lesson costs every later game.
  Its first playbook learned "fishing is unproven" from a bug (the right seat's boat
  couldn't leave its harbour); that playbook is archived in
  `agent_memory/archive/`.

### haiku-memory-2

**haiku-memory with its memory split by kind, after MongoDB Agent Engine's
[memory types](https://www.mongodb.com/docs/agentengine/add-features/memory-types/):
facts measured by code, rules written by Haiku that cite them, and the most similar
rounds from its earlier games at every decision.**

```mermaid
flowchart TD
    A[Game starts] --> B["System prompt: rules of the game +<br/>facts.json (measured by code) +<br/>rules.md (Haiku's rules, citing facts)"]
    B --> C["Each round: find the 3 most similar rounds<br/>from earlier games in rounds.jsonl<br/>(one per game)"]
    C --> D["The round's state + those rounds<br/>(situation, what it did, what came of it)<br/>join the game's conversation"]
    D --> E[Haiku plans the round; carried out as haiku's plan]
    E --> F{Game over?}
    F -- no --> C
    F -- yes --> G["Code appends every round to rounds.jsonl<br/>and the game to games.jsonl,<br/>then recomputes facts.json"]
    G --> H["Reflection: rewrite rules.md,<br/>every rule citing facts by label"]
```

| Memory | Agent Engine type | File | Written by |
|---|---|---|---|
| the game so far | short-term | (the conversation) | the game |
| what is true: fishing gold a round, crop deaths, second-house timing and results, seat records | semantic | `facts.json` | **code**, after each game |
| how to play | procedural | `rules.md` | Haiku's reflection |
| what happened in each past round | episodic | `rounds.jsonl` | code, after each game |
| the game's rules | taxonomic | the system prompt | fixed |

- **Why split them:** haiku-memory's single playbook mixed numbers and rules, and
  Haiku rewrote both every game: it misquoted its own record (seat counts adding up
  to 21 of 20 games). Here the numbers are computed, so they can't drift, and a rule
  cites `[fishing.per_round]` instead of restating "4.1 gold".
- **Similar rounds:** situations are compared on round (as a share of the game),
  houses, food, gold, factories, the score gap and the opponent's houses. Each comes
  with what it did (bought, fished, what fishing earned), the round's score against
  the opponent's, and whether that game was won. This is memory for the decision at
  hand, not only general lessons.
- **Citations are checked:** the notes count each reflection's citations and list
  any label that isn't a real fact.
- **haiku-fa** and **haiku-memory-2-fa** are haiku and haiku-memory-2 advised by
  code-planner-fish instead of the code-planner, for the memory experiment
  (PLAN.md §11); haiku-memory-2-fa keeps its memory in `agent_memory/haiku-memory-2-fa/`.
- Facts also cover population control: schools and census two-thirds of the way
  through a game, against the result (PLAN.md §11.1).
- **Each kind of memory can be switched off**, to find out which one helps (PLAN.md
  §11): `conversation` (the whole game as one conversation; off, it gets a summary
  of its last 4 rounds, like plain haiku), `facts`, `rules` (off, there is no
  reflection call), `rounds` (similar past rounds) and `impact` (decision-impact
  lessons, below; off by default here, on in haiku-memory-4). Name the ones it keeps:
  `haiku-memory-2-fa[facts,rules]`, or `haiku-memory-2-fa[]` for none. What is
  switched off is still recorded, never shown. Each spec gets its own memory folder
  (`agent_memory/<spec>`), and `UTOPIA_MEMORY_COPY=N` adds `-copyN` so copies of one
  arm learn side by side.
- **claude-memory-2** is haiku-memory-2 under a name that fits any Claude model:
  Claude Haiku 5.5 by default, another with `@claude:<model>`
  (`claude-memory-2[]@claude:claude-sonnet-5-5`). Its memory folder is named after its
  spec, and cost is priced by the model that made each call.
- Files in `agent_memory/haiku-memory-2/` (`UTOPIA_HAIKU_MEMORY2_DIR` to move them);
  games run one after another, like haiku-memory.

### haiku-memory-3

**haiku-memory-2's design with its memory in MongoDB Atlas Agent Engine itself,
through the `agent-engine-sdk-memory` SDK, run locally (`agentengine dev up`:
MongoDB, the memory server and its proxy in Docker; see
[agentengine-memory/README.md](agentengine-memory/README.md)).**

```mermaid
flowchart TD
    A[Game starts] --> B["get_semantic: my rules<br/>(system prompt)"]
    B --> C["Each round: build_context(query = the situation)<br/>Voyage embeddings + vector search over<br/>semantic, episodic and procedural memory"]
    C --> D[Haiku plans the round with what came back]
    D --> E["record_turn: the question and the answer"]
    E --> F{Game over?}
    F -- no --> C
    F -- yes --> G["save_episode for every round,<br/>save_semantic for every fact (code-measured)"]
    G --> H["Reflection: new rules,<br/>save_semantic(upsert) as &lt;scope&gt;.rules"]
    E -. "in the background" .-> X["Agent Engine extraction (Claude Haiku 5.5)<br/>turns the recorded turns into memories of its own"]
```

- **The same agent as haiku-memory-2;** only where memory lives and how it is found
  changes. Code still measures the facts; Agent Engine stores them, the round
  records and the rules, and **chooses what the agent sees** each round.
- **Workarounds for the preview** (SDK 0.11.9, CLI 0.1.120): fact labels and
  procedure names are unique across the org, not per user, so both carry the memory
  scope; procedures can't be updated by the local backend, so the rules are a
  semantic memory replaced by upsert; taxonomic extraction failed every time with
  Haiku 5.5, so it is off; new writes take seconds to become searchable, so the agent
  waits 10 s after each game.
- **What Agent Engine retrieved** (every context is in `contexts.jsonl`): about 12
  facts and 2 past rounds a round, in 0.26 s. Vector search matches past rounds on
  their wording more than their numbers: the rounds it returned had the same round
  number 57% of the time, the same number of houses 66%, and differed by 23 gold and
  21 points of score gap on average. It also returned the rules, already in the system
  prompt.
- **What its extraction added:** episodic summaries of each game; its semantic and
  procedural passes extracted nothing in 20 games. It runs on our Anthropic key.
- **haiku-memory-3a** is the same agent ending each game with a result turn, so Agent
  Engine's extraction can link decisions to outcomes itself. Making extraction work
  needed unique session IDs per scope, whole user/assistant exchanges, and
  claude-sonnet-5 as the extraction model (Haiku 5.5 ran out of output budget);
  custom extraction prompts are ignored locally. Extraction then costs about $1 per
  30 x 60 game, roughly 70 times the agent. PLAN.md §7.11 has the details.

---

### haiku-memory-4

**haiku-memory-2's memory plus what decisions like the one in front of it led to:
decision-impact lessons from every logged game, retrieved from Agent Engine by the
round's situation.**

```mermaid
flowchart TD
    A[Round starts] --> B["code-planner-fish's suggestion"]
    B --> C["haiku-memory-2's memory: the game so far,<br/>facts, its rules, the 3 most similar past rounds"]
    C --> D["The round's situation as tags: game length,<br/>phase, census band, schools against the opponent"]
    D --> E["Agent Engine decision_impact: exact filters on those tags,<br/>ranked by similarity to the round's question"]
    E --> F{"Lessons for exactly<br/>this situation?"}
    F -- yes --> G["Up to 4 decision lessons, one per purchase,<br/>plus 2 lessons about runs of decisions"]
    F -- no --> H["The nearest situation that has some,<br/>keeping schools before census, marked as nearest"]
    H --> G
    G --> I["Haiku plans the round with all of it"]
```

- **Why:** the line so far stored what was done and how that round or game ended.
  haiku-memory-3 put memory in Agent Engine but retrieved by vector search over text,
  which matched wording, not situations. This one adds the consequences of decisions
  and retrieves them by the situation's tags, and keeps haiku-memory-2's memory as it
  is, so any gain is the impact memory's.
- **What it sees each round**, in a block headed "WHAT DECISIONS LIKE THIS ONE LED
  TO": up to 4 lessons about single purchases for its situation (what each was worth
  by the next round, 5 rounds and the end, simulated; and what followed, measured; with
  case counts), and 2 about runs of decisions in that phase of the game. About 600
  tokens a round.
- **The lessons don't change during play.** They were built once from the archive
  (121 lessons, scope `decision-impact-v1`); rebuilding them after more games is
  `tools/impact_report.py`, then `tools/impact_to_agent_engine.py --scope decision-impact-v2`.
- **Advised by code-planner-fish** and keeps its own memory folder
  (`agent_memory/haiku-memory-4/`), like the other `-fa` agents.
- **If Agent Engine is down** the round goes ahead without the lessons, and its notes
  say so. `UTOPIA_IMPACT_BACKEND=file` reads the same lessons from `lessons.jsonl`
  instead; the two choose the same situation's lessons, but rank them differently
  (Agent Engine by similarity to the question, the file by the purchases the planner
  suggests).
- **Switches still work:** `haiku-memory-4[impact]` is the impact memory alone,
  `haiku-memory-4[conversation,impact]` with the game so far, and so on.
- **Cost:** as haiku-memory-2 plus about 600 input tokens a round; retrieval is
  local.
- **Weakness:** its lessons are only as good as the extraction (the planner plays the
  rest of every simulated game, measured outcomes carry how well games were going,
  and the long-game lessons rest on 36 games), and they stay fixed while it plays.
- **Results** (PLAN.md §11.1, against code-planner-fish, game by game against the
  no-memory arm `haiku-memory-2-fa[]`): at 10 × 30 s, +2.2 a game (64 games, interval
  −5.5 to +9.8); at 30 × 60 s, +30.3 (32 games, −55.9 to +116.5), no better than
  haiku-memory-2-fa's memory alone (+32.9). The lessons on their own
  (`haiku-memory-2-fa[impact]`) were −21.1. Nothing yet clear of zero.

### Decision-impact memory (`decision_impact`)

**A memory, not yet an agent: what a decision, or a run of decisions, led to, computed
by code from every logged game, kept in Agent Engine as a custom memory type and
retrieved by the situation the agent is in.**

Every memory above stores what was done and how that round or game ended. This one
links a decision in round k to what came after it. The idea came from asking whether
memory had been missing the impact of decisions, not just their record (PLAN.md §11).

```mermaid
flowchart TD
    A["Every logged game, every player<br/>(runs/**/result.json)"] --> B["Island-rounds: the situation, what was bought,<br/>fishing gold, the round's score against the opponent's"]
    B --> C["Measured: the score gap next round,<br/>over 5 rounds and to the end"]
    B --> D["Simulated: the round with and without one purchase,<br/>the planner playing the rest in both"]
    B --> E["Runs of decisions: 10-round windows<br/>(5 in 10-round games) and what followed"]
    C --> F["Lessons: one short text per situation and choice,<br/>with its numbers and how many cases"]
    D --> F
    E --> F
    F --> G["Agent Engine custom type decision_impact,<br/>tagged by situation"]
    G --> H["Each round: exact filters on the situation's tags,<br/>then ranked by similarity to the question"]
```

**Tags** (declared in `agentengine-memory/project-config.yaml`; create-only, so they
can't be changed once the server has made the type):

| Tag | Values | Meaning |
|---|---|---|
| `game_length` | 10, 30 | rounds in the game |
| `phase` | early, middle, late | the game in thirds |
| `census_band` | under_1200, 1200_1600, over_1600, any | the island's census at the round's start (`any` for runs) |
| `schools_gap` | behind, level, ahead, any | its schools against the opponent's |
| `kind` | decision, pattern | one purchase, or a run of decisions |
| `choice` | housing, school, factory, crops, fishing_boat, hospital (decisions); school, housing, fishing_boat, rounds_fished (patterns) | what the lesson is about |
| `source` | all | whose games (every lesson so far pools every player) |

An example lesson, retrieved for "round 15 of 30, census 1,450, 3 schools against the
opponent's 6, 70 gold: a house or a school?":

> 30-round game, middle rounds, census 1,200 to 1,600, fewer schools than the
> opponent: buying a school was worth +4 points by the game's end (+3 the next round,
> +4 over 5 rounds; 118 cases); one more than was bought, when affordable, would have
> been worth +7 by the end (+3 the next round; 11 cases); measured, rounds that bought
> one were followed by a score gap +45 over the next 5 rounds against rounds that
> didn't (118 against 109).

The simulated and measured numbers can disagree this much (+4 against +45): the
measured one also carries how well those games were already going, so a lesson shows
both and says which is which.

- **What it's built from:** 292 games (identical code-vs-code repeats dropped), 7,240
  island-rounds (planner 5,090, LLM 2,040, other 110), 1,892 windows; 121 lessons
  (105 decision, 16 pattern), each resting on at least 10 cases.
- **How far ahead it looks:** next round, 5 rounds and the end of the game, because
  the next round alone points the wrong way about a quarter of the time in 10-round
  games, and a single decision's effect is mostly visible within 5 rounds (10-round
  games) or 3 (30-round games, where later play catches up). In long games runs of
  decisions carry the effect, so they get their own lessons.
- **What it says** (PLAN.md §11.1): in 10-round games a house is worth +15 to +18 by
  the end, and one more school or factory than was bought costs 23 to 57 while looking
  +1 to +3 the next round. In 30-round games single purchases are worth a few points
  (boats more); 3+ schools in the first 10 rounds were followed by +46 to the end,
  against +4 for 1–2, and buying 2+ boats in 10 rounds by −93 to −117.
- **The simulator** is the step 5 economy model: replaying each island's logged
  purchases gets round scores exact 53% of the time and within 5 points 84%.
- **Files:** `src/agentic_utopia/impact.py` (extraction), `impact_memory.py` (lessons
  and the Agent Engine store), `tools/impact_report.py` (records and
  `agent_memory/decision-impact/report.md`, about 7 minutes on 16 cores),
  `tools/impact_to_agent_engine.py` (lessons into Agent Engine, then a retrieval check).
- **Two local workarounds** (agentengine-memory/README.md): the SDK's `save` and
  `retrieve` don't send a `user_id` for custom types, so the store posts through the
  SDK's transport with it in the body; and local retrieval isn't scoped by user, so
  the store keeps only its own scope's records (`decision-impact-v1`).
- **How agents use it:** the `impact` memory switch puts the lessons for the round's
  situation into each round's message (haiku-memory-2 agents, by spec), and
  **haiku-memory-4** plays with it on by default, from Agent Engine.
- **Weakness:** the simulator has the planner play the rest, so the planner's own
  choices tend to look right; measured outcomes also carry how well each game was
  already going; and there are only 36 thirty-round games, so the long-game lessons
  rest on small samples.

### strategy-memory and claude-strategy-memory

**Step S's agents (PLAN.md §12): code-planner-fish carries out a strategy, chosen at
rounds 1, 11 and 21 from a small menu, and a strategy ledger remembers what each choice
was worth. The code version chooses by Thompson sampling; the Claude version asks
Claude, with the same memory in front of it.**

```mermaid
flowchart TD
    A["Decision point: rounds 1, 11, 21"] --> B["The situation, as seen on the screen:<br/>totals, gold, census, schools and houses<br/>on both islands, rebels, the opponent's fishing"]
    B --> C["Look-ahead: the simulator's cost of each<br/>economy arm against the planner's own plan"]
    C --> D["Strategy ledger: each arm's past value<br/>at this point, by seat"]
    D --> E{Chooser}
    E -- strategy-memory --> F["Thompson sampling: a normal posterior per arm<br/>(look-ahead as a one-game prior), sample, take the best"]
    E -- claude-strategy-memory --> G["Claude reads the menu, ledger, calibration,<br/>past opponents and this game, and picks an arm"]
    F --> H["Executor (code-planner-fish) plays the arm<br/>every round until the next point"]
    G --> H
    H --> I["After the game: each choice's value =<br/>my points from that point on − the opponent's"]
    I --> J["ledger.jsonl, plus fishing calibration<br/>(rounds.jsonl) and what the opponent did"]
```

| Point | Arms |
|---|---|
| **Round 1** | `planner` (code-planner-fish's plan), `house-first`, `schools` (3 by round 10), `discount` (later rounds ×0.97 a round) |
| **Round 11** | `planner`, `schools` (9 by round 20), `pt-raid`, `rebels` (3 a round beyond a reserve of 60) |
| **Round 21** | `planner`, `rebels-3`, `rebels-5` (reserve 30), `pt-raid`, `rebels-3+pt-raid`; the economy chosen at round 11 carries on |

- **Why a menu:** §11's agents were asked to second-guess the planner every round, and
  mostly followed it or lost by departing. Here the planner does the arithmetic and
  the choice is the one thing it can't make: which strategy to play. The arms are
  step P's levers, and the descriptions say what each does, not how it did in P, so
  what is known about them has to come from the agent's own games.
- **What a choice is worth:** the margin over the rest of the game from that point,
  so a round-21 choice is judged on rounds 21–30 only (much less noisy than the
  whole game), and an early choice carries what it set up.
- **The executor** is the probes' code in one class (`StrategyPlayer`): the economy
  levers change what the planner may buy this round; rebels go with gold beyond the
  reserve after the purchases; the PT raid sets aside 40 gold for a PT boat while the
  opponent has a fishing boat, then hunts it instead of fishing.
- **Calibration:** it plans with its own measured fishing gold (as
  code-planner-fish-memory does), and records its forecast at each point against the
  final total, which Claude is shown.
- **Opponents in general:** each game records what the opponent visibly did (rounds it
  fished, gold left idle at rounds 20 and 30, whether it used a PT boat). Claude sees
  the averages and this game so far; the code chooser doesn't use them yet.
- **Frozen checkpoints:** `UTOPIA_MEMORY_FROZEN=1` reads memory and never writes it,
  and the code chooser takes the best posterior mean instead of sampling. That is how
  step C evaluates a checkpoint.
- **Cost:** strategy-memory none; claude-strategy-memory three calls a game, about
  $0.003 with Haiku 5.5. The calls block, so play it in lockstep.
- **Files:** `agents/strategy.py`; memory in `agent_memory/<spec>/` (`ledger.jsonl`,
  `rounds.jsonl`, `games.jsonl`).
- **Weakness:** a menu of eleven arms is what it can learn, no more; the code chooser
  ignores the opponent; the Claude chooser's calls would stall a realtime game.

### claude-strategy-memory-opp

**claude-strategy-memory with its strategy ledger in Agent Engine, split by what the
opponent does: at each decision point Claude sees what each arm was worth against
opponents like this one, beside the every-opponent ledger.** Built after step G, whose
pooled ledger kept the PT raid on the menu against opponents that answer it (PLAN.md §12.1).

```mermaid
flowchart TD
    A["Decision point: rounds 1, 11, 21"] --> B["The opponent's profile: who it is,<br/>whether it fishes, whether it answers a raid<br/>(this game so far, else earlier games against it)"]
    B --> C["Agent Engine strategy_ledger: exact tags,<br/>most specific first: this opponent and its traits,<br/>the traits alone, fishing alone, every opponent"]
    C --> D{"At least 6 decisions<br/>at this level?"}
    D -- no --> C
    D -- yes --> E["Claude: the menu with that level's ledger,<br/>the every-opponent ledger for comparison,<br/>the profile, look-ahead, calibration"]
    E --> F["Executor plays the arm (as claude-strategy-memory)"]
    F --> G["After the game: each decision saved to Agent Engine<br/>and ledger.jsonl, tagged with the whole game's profile"]
```

| Trait (tag) | Values | Seen as |
|---|---|---|
| `opponent` | its name | who sits across: a person knows who they're playing (`Agent.opponent_name`) |
| `fishes` | yes, no | out in a fishing boat in at least half the rounds |
| `answers_raid` | yes, no, untested | while my PT boat is on the water: its gold falls by exactly 25 (a fishing boat, the only thing at that price) = no; 3 rounds of it without = yes |

- **Why the traits and not just the name:** against an opponent it has played, the name
  finds its games; against one it never has, the traits find opponents that behave
  alike (code-planner-fish-noisy answers a raid as the wary planner does; code-planner
  doesn't fish, so there's nothing to raid).
- **The store:** custom type `strategy_ledger` (agentengine-memory/project-config.yaml),
  one record per decision, tags `scope` (the memory folder: exact isolation, since local
  retrieval isn't scoped by user), `point`, `arm`, `opponent`, `fishes`,
  `answers_raid`, `seat`; the value and game number in its metadata. Retrieval takes
  every record matching the tags (up to 100), so ranking by similarity plays no part:
  Agent Engine is the store and the exact filter. `UTOPIA_LEDGER_BACKEND=file` reads
  the same records from `ledger.jsonl` with the same filters, which chooses the same
  records.
- **Checkpoints:** `scope.txt` in the folder names the training scope, and a frozen
  copy reads only the games its own `ledger.jsonl` holds.
- **If Agent Engine is down** it uses the pooled ledger from the file and notes it.
- **Run it with** the local stack up (agentengine-memory/README.md) and
  `AGENTIC_MEMORY_BASE_URL=http://localhost:<oe port> uv run --extra agentengine ...`.
- **Cost:** as claude-strategy-memory, about $0.003 a game with Haiku 5.5.
- **Weakness:** the traits are what its own play reveals: answers_raid stays untested
  against an opponent it never raids, and fishing tells nothing at round 1, so the
  first decision rests on the name alone.

### claude-strategy-memory-rules and claude-strategy-memory-recall

**Two more memory structures for the same Haiku strategist, for the memory bake-off
(PLAN.md §12.1, step M): rules it writes for itself on top of the ledger, and recall of
similar past decisions in place of the ledger.** Code in `agents/memory_variants.py`.

| Agent | Memory at each decision point | Agent Engine type |
|---|---|---|
| claude-strategy-memory | the strategy ledger, pooled over every opponent | (file) |
| claude-strategy-memory-opp | the ledger split by the opponent | custom, exact tags |
| **claude-strategy-memory-rules** | the pooled ledger, the opponent's name, and its own rules | procedural (a file) |
| **claude-strategy-memory-recall** | no ledger: the 12 past decisions at this point most like this one | episodic, vector search |

- **Rules:** after every game a reflection call reads the old rules, the ledger at each
  point, the games by opponent and this game's decisions with what they were worth, and
  rewrites `rules.md` (at most 250 words, each rule citing the ledger, e.g.
  "[r11 pt-raid: 4 games, mean +128]"). Every version is kept in `history/vNNN.md`. A
  failed reflection keeps the old rules. Frozen, it reads the rules and never rewrites them.
- **Recall:** each decision is saved as text: the situation (round, seat, opponent,
  totals, gold, census, schools, houses, rebels), what the opponent visibly did (fishing,
  answering a raid), the arm chosen and what it was worth. At a decision point the
  situation in the same words is the query, and Agent Engine returns the most similar
  records at that point (custom type `strategy_ledger`, its own `scope`). Claude sees
  them one by one, with no averages: memory the way a person remembers games, not a table.
  A frozen copy keeps only records from games its own folder holds.
  `UTOPIA_LEDGER_BACKEND=file` ranks the same records by word overlap instead.
- **Run them** as claude-strategy-memory-opp, with the local stack up and
  `AGENTIC_MEMORY_BASE_URL` set. The bake-off is `tools/bakeoff.py`.
- **Cost:** rules about $0.004 a game (three decisions and a reflection); recall about
  $0.003.
- **Results** (PLAN.md §12.1, step M; 48 games, 16 seeds): **recall is the best memory
  of the bake-off.** Against the two opponents it never met, it beats every other memory
  by +80 to +107 a game, each interval clear of zero: it played what it learned against
  greedy (which doesn't fish) against code-planner (which doesn't either). Against the
  opponent it trained on, no memory beat an empty one. Rules was below the empty memory
  everywhere.
- **On other models** (PLAN.md §12.1, the model league; 192 games): recall runs on any
  model (`@ollama:`, `@openrouter:`, `@jev:`), and Haiku's frozen memory carries.
  qwen3.6:35b-a3b, local, played it as well as Haiku (+11, −97 to +119) and had the best
  margin of the four (+70 a game); Haiku beat Jev 1.13 by +133 and qwen beat LFM2.5-24B
  by +119, both clear of zero.
- **Weakness:** rules can say more than the ledger supports (it is told not to swing on
  one game); recall's similarity is over wording, which matched situations poorly for
  haiku-memory-3, and twelve records are a small sample of a noisy value.

## 4. Side by side

| | idle | random-buyer | fixed-build-order | fisher | greedy | code-planner | code-planner-fish | haiku | haiku-memory | haiku-memory-2 | haiku-memory-3 | haiku-memory-4 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Decides by** | nothing | dice | a fixed list | a state machine around one boat | the economy model, one round ahead | a simulation of the rest of the game | the code-planner's simulation, with fishing gold | Claude Haiku 5.5 once a round, advised by the code-planner | as haiku, plus its playbook and the game so far | as haiku, plus measured facts, its own rules and similar past rounds | as haiku-memory-2, with what Agent Engine retrieves | as haiku-memory-2, plus decision-impact lessons for its situation from Agent Engine |
| **When it buys** | never | ~every 2 s, if any gold | as soon as the next item is affordable | between catches | whenever something raises this round's score | a planned set at each round start | a planned set at each round start | its planned set, once it has thought | as haiku | as haiku | as haiku | as haiku |
| **Where it builds** | — | a random free square | nearest free square | nearest free square | nearest free square | nearest free square | nearest free square | nearest free square | nearest free square | nearest free square | nearest free square | nearest free square |
| **Looks at the score** | no | no | no | no | yes | yes, to the end of the game | yes, to the end of the game | yes, with the code-planner's forecast | yes, and its own past rounds | yes, and similar rounds from earlier games | yes, and retrieved past rounds | yes, similar past rounds, and what decisions like this one led to |
| **Saves gold on purpose** | — | no | yes (waits for the next item) | yes (waits for the next item) | no (saves only when nothing helps) | yes, when a later buy is worth more | yes, when a later buy is worth more | when it chooses to | when it chooses to | when it chooses to | when it chooses to | when it chooses to |
| **Fishes** | no | no | no | yes | no | no | yes, every round after buying | yes, when it chooses to | yes, when it chooses to | yes, when it chooses to | yes, when it chooses to | yes, when it chooses to |
| **Uses rebels or PT boats** | no | by chance | no | no | no | no | no | rebels when it chooses; no PT boats yet | rebels when it chooses; no PT boats yet | rebels when it chooses; no PT boats yet | rebels when it chooses; no PT boats yet | rebels when it chooses; no PT boats yet |
| **Looks at the opponent** | no | no | no | no | no | no | no | yes: their gold, scores and island | yes: their gold, scores and island | yes: their gold, scores and island | yes: their gold, scores and island | yes: their gold, scores and island |
| **Main weakness** | everything | random, and can block its own harbour | slow, rigid | grows its population | short-sighted | only as good as its simulator | pirates: a lost boat wipes out its edge | inherits the code-planner's economy; thinking costs game time | learns from little evidence; a wrong lesson persists | a rule can still misread the fact it cites | retrieval matches wording, not numbers | its lessons are fixed, and the long-game ones rest on 36 games |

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

**Planner vs greedy series** (10 seeds × both seats, 10 × 30 s; PLAN.md §7.9): the
planner won **all 20 games**, by **+39.3 points a game** (95% interval +33.1 to
+45.5), mean score 527 to 488. That matches what its simulator predicted (528 vs
488), so the model is accurate enough that what it plans is what it gets.

**Haiku vs code-planner** (one realtime game, 10 × 30 s, seed 400, Haiku on the
left): code-planner won **531–524**. Haiku followed the code-planner's suggestion
for 7 rounds, then bought a boat and fished, winning rounds 9 and 10 by 4 points
each; it lost the game in round 4, 2 gold short of a house.

**Haiku strategists vs code-planner** (10 seeds × both seats, 10 × 30 s, lockstep,
seeds 500–545, after the fishing fix), with code-planner-fish on the same seeds for
comparison:

| Agent | Record | Mean score (code-planner) | Margin | 95% interval | Fishing gold a game | Cost |
|---|---|---|---|---|---|---|
| haiku | **14–6** | 538.6 (519.5) | **+19.1** | +5.3 to +33.0 | 45 | $0.08 |
| haiku-memory | 14–6 | 535.6 (524.6) | +11.1 | −6.3 to +28.4 | 38 | $0.11 |
| haiku-memory-2 | **17–3** | 555.2 (523.5) | **+31.8** | +15.2 to +48.3 | 41 | $0.10 |
| haiku-memory-3 | 13–7 | 531.0 (523.6) | +7.3 | −7.7 to +22.3 | 38 | $0.15 + extraction |
| haiku-memory-3a | 15–5 | | +15.9 | | | $0.15 + extraction |
| *code-planner-fish* | *14–6* | *548.4 (524.0)* | *+24.4* | *+8.1 to +40.7* | | *none* |

**Against code-planner-fish, game by game** (same seeds and seats): haiku −5.2,
haiku-memory −13.3, **haiku-memory-2 +7.3** (ahead in 13 of 20, interval −13.7 to
+28.4), haiku-memory-3 −17.1, haiku-memory-3a −8.4. So plain haiku's lead over the
code-planner is fishing, and a code agent that fishes matches it. Only the
memory agent with code-measured facts is ahead of it, and not yet clearly (PLAN.md
§7.12, §11).

haiku-memory-2 did best, and **got better as it went**: +21.2 a game over its first
10 games, +42.3 over the last 10 (plain haiku on the same games: +22.5, then +15.8).
Paired game by game against plain haiku it was ahead in 14 of 20, +12.6 a game, but
that interval (−8.2 to +33.4) still includes zero. Its rules cited facts 12 times per
reflection, never a made-up label, though one rule ("follow the planner by default")
runs against the fact it cites (games departing from the planner more often did
better).

haiku-memory-3, the same design on Agent Engine, did worse than haiku-memory-2
(game by game: −24.4, interval −44.6 to −4.3, behind in 13 of 20) and got worse as it
went (+14.0, then +0.6). The likely reason is what retrieval chose: vector search
over text found rounds that read alike rather than situations that were alike, and
facts filled most of the token budget, where haiku-memory-2's formula always showed
the three nearest situations by the numbers.

Plain haiku beats the code-planner with an interval clear of zero; the margin is
fishing, the one thing it does that the planner doesn't (code-planner-fish, above,
confirms it). Memory didn't add to that:
its playbook settled down (20 versions, no lesson reversed, every lesson tagged with
its evidence) but it fished a little less. Before the fix (seeds 400–420, 10 games
each) haiku was 7–3 (+5.4) and haiku-memory 5–5 (−16.5), with fishing from the right
seat earning almost nothing.

**Long games** (30 × 60 s, 5 seeds × both seats, against code-planner; PLAN.md §7.12):
haiku **3–7** (−36.1), haiku-memory-2 **4–6** (−115.7), code-planner-fish **8–2**
(+51.8). Both LLMs win rounds 1–10 and lose rounds 11–20: they skip the planner's
schools and factories for housing and replacement boats, their population runs away
(haiku-memory-2's three blowouts ended at census 2,300–2,700 against about 1,400),
and every point gets dearer. The school gap at round 20 correlates +0.83 with the
final margin.

**Showcase game** (30 rounds × 60 s): greedy beat fisher **2,131–1,594**. Round by
round in the [graph page](https://claude.ai/artifact/69ttoexCu8jbFzZGRAFxUj).

**What this does and doesn't show.** Every agent beats idle; the planner beats
greedy decisively, and greedy beats fisher. Apart from those two series, each pairing
is **one game on one seed and one seat**, so the middle of the order (random-buyer,
fixed-build-order, fisher) isn't settled. A proper ranking with confidence intervals
is step 9.

---

## 6. Agents in other processes

Either seat can be any program, in any language, that speaks the **agent wire
protocol**: newline-delimited JSON over TCP, documented in
[`agents/wire.py`](src/agentic_utopia/agents/wire.py). Give `play` or `series` a
`cmd:` spec and the host starts the program and waits for it to connect:

```
uv run utopia-agent play --left "cmd:python3 examples/random_agent.py" --right greedy
uv run utopia-agent series "cmd:uv run python examples/builtin_agent.py code-planner" greedy
```

```mermaid
sequenceDiagram
    participant H as Host (utopia-agent)
    participant A as Agent process
    A->>H: hello (protocol 1, name)
    H->>A: start (side, rounds, seconds, seed)
    loop whenever the seat has nothing running
        H->>A: observe (the whole game state)
        A->>H: command (build / launch / rebels / take_boat / anchor / steer / chase_fish / wait)
        H->>A: result (succeeded or failed, and why)
    end
    H->>A: bye (final scores)
```

- **In lockstep the host waits for each answer**, so the game is frozen while the
  agent thinks. **In realtime it doesn't**: the question stays open and the game
  runs on, so a slow agent loses its own time but never holds up the other seat.
- A malformed reply or an unknown command is logged as a protocol problem and the
  seat waits half a second before being asked again; an agent that hangs up does
  nothing for the rest of the game. Neither crashes the match.
- `chase_fish` takes `until_gold` and/or `seconds` instead of a Python stop
  condition.
- **Two examples:** `examples/random_agent.py` uses only the protocol and the Python
  standard library. `examples/builtin_agent.py NAME` runs any built-in agent (except
  the fisher) out of process.
- **Checked:** the planner run out of process, against greedy on the same seed and
  seat, played **exactly the same game** as in process: all 690 RAM checkpoints
  matched, with the same 156 inputs on the same frames.

### Local models

Any LLM strategist can play on a local Ollama model instead of Claude Haiku 5.5: add
`@ollama:<model>` to its name.

```
uv run utopia-agent play --left "haiku-fa@ollama:qwen3.6:35b-a3b" --right code-planner-fish --headless
```

`agents/ollama.py` gives the agent a client that speaks to Ollama but looks like the
Anthropic one, so the memory agents run unchanged, each model with its own memory
folder. Switches and a local model combine:
`haiku-memory-2-fa[conversation]@ollama:qwen3.6:35b-a3b` (`agents/specs.py`). Ollama
is set to answer 4 requests at once (`launchctl setenv OLLAMA_NUM_PARALLEL 4`, then
restart the Ollama app); that setting lasts until the Mac restarts. A decision takes 37–45 s on qwen3.6:35b-a3b and 81–89 s on qwen3:4b (M5 Max),
so run them in lockstep. Several games deciding at once queue on the GPU: in the model
league qwen3.6's median wait was 279 s against 81 s of its own compute, and LFM2.5-24B's
1,483 s against 152 s. A strategy note records Ollama's own time as `model_s`;
`UTOPIA_OLLAMA_TIMEOUT` sets how long to wait (default 15 minutes).

`@openrouter:<model>` plays a chat model on OpenRouter and `@jev:<model>` TypeSafe's
Jev, a decision model that only answers a choice from an enum, so it serves the strategy
agents only (`agents/openrouter.py`; both read `OPENROUTER_API_KEY`).

## 7. Adding an agent

1. Subclass `Agent` (`agents/base.py`): set `name`, implement `act(obs)` to return a
   command or `None`, and optionally `reset(...)` and `on_result(command)`.
2. Register it in `agents/baselines.py` (`REGISTRY`, or `_register_more` for an
   agent in its own module).
3. Give it decision tests from hand-built states, as in `tests/test_agents.py`.
4. Try it: `utopia-agent play --left <name> --right greedy`, then a `series`.

Or write it in any language against the wire protocol (section 6) and pass
`--left "cmd:<command>"`.
