# Agentic Utopia — Plan

Agents that play Mattel Intellivision **Utopia** (1981) against each other in real
time, in an emulator. Any match can be watched live or rendered to MP4 on request.

This is the sibling of [`../agentic-pac-man`](../agentic-pac-man), and deliberately
reuses its architecture and its hard-won lessons. **Steps 0–7 and 8a are done and
passed** (§7.1–7.9), and 8b is mostly done: Claude Haiku 5.5 strategists with and
without memory (§7.11–7.12). Since 2026-10-19 this is the main project (Pac-Man is
paused). **The current plan, and the research question behind it, is §11.**

> **Status of the facts below.** Each fact is tagged with where it came from:
> **[verified]** observed in MAME during step 0 (§7.1), **[manual]** the published
> instructions, **[RE]** Joe Zbiciak's disassembly, **[inferred]** my reading, not
> sourced. Pac-Man's RAM map taught that a plausible unverified fact is worse than
> none, so every one of these gets checked before an agent relies on it.

---

## 1. Goals

- Drive Utopia from Python with an emulator, reading game state from **RAM, never pixels**.
- Run **two agents head to head in real time**, one per controller, one per island.
- **Watch a match live** between two agents, in a MAME window at normal speed.
- **Render a match to MP4 on request**, not by default, ideally overlaid with what each
  agent was trying to do. Most evaluation games run headless with no video at all.
- A **ladder of agents**, from do-nothing to LLM strategists, compared properly:
  matched conditions, both seats, enough games to resolve a difference.

### Non-goals (for now)

- Reinforcement learning or training loops (same as Pac-Man).
- Computer vision.
- Sharing a library with `agentic-pac-man`. Copy and adapt first; extract shared
  pieces only once both projects have stabilised and the real overlap is visible.

---

## 2. The game

Utopia was designed by Don Daglow for the Intellivision (1981–82). It's widely cited
as one of the first sim / god games and an ancestor of real-time strategy.

- **Two islands.** Player 1 rules the left island (green cursor), Player 2 the right
  (red cursor). **[manual]**
- **Setup.** Player 1 enters the number of rounds (1–50, default 15) and the round
  length (30–120 s, default 60) on the keypad, confirming each with Enter. **[manual]**
- **Money.** Each player starts with **100 gold bars** and gets **10 more every
  round** whatever they do. **[manual]**
- **Winning.** You win on **points, not gold**. Points are scored at the end of every
  round, and the highest total after the last round wins. **[manual]**
- **Rounds.** Play is real time inside a round. When the clock runs out, the action
  freezes for a few seconds while income, population and score are calculated, then
  play resumes where it left off. **[manual]** The pause lasts **3.48–3.50 s** and
  shows "SCORES" then "TOTALS" in the status line **[verified]**.
- **Status line** (bottom row): left gold, **rounds left** (counts down, not the round
  number), seconds left, right gold **[verified]**.
- **Game over** shows "FINAL SCORE / TOTALS" and stays there; Enter does not restart
  the game **[verified]**. The cursors disappear.
- **No computer opponent on Intellivision.** One-player mode just leaves the second
  island idle. The ColecoVision port (Team Pixelboy, 2010s) *added* a computer
  Player 2, which may be useful as a reference opponent. **[manual, sources disagree
  by port]**

### 2.1 What you can buy

| Key | Item | Gold | Effect **[manual]** |
|---|---|---|---|
| 1 | Fort | 50 | Protects one square in every direction against rebels; also protects boats against pirates and enemy PT boats if it is on the shoreline |
| 2 | Factory | 40 | ≥4 gold per round, more as well-being rises; pollution raises the death rate |
| 3 | Acre of crops | 3 | Feeds ~500; rain passing over can earn bonus gold; lasts ~3 rounds and then needs replanting |
| 4 | School | 35 | Raises well-being and factory productivity |
| 5 | Hospital | 75 | Raises population and factory productivity |
| 6 | Housing project | 60 | Houses 500; raises score and "harmony" |
| 7 | Rebels | 30 | Dropped at a **random** spot on the *opponent's* island; they destroy what they land on |
| 8 | PT boat | 40 | Appears in your harbour. Blocks pirates; sinks the opponent's fishing boats by moving onto them. Can't attack while anchored |
| 9 | Fishing boat | 25 | Appears in your harbour. Feeds 500, earns 1 gold per round, plus **1 gold per second while stopped over a school of fish** |

### 2.2 Controls

The Intellivision controller has a 16-direction **disc**, a **12-key keypad** with a
per-game overlay, and **side action buttons** (the two top buttons do the same thing,
leaving three distinct buttons).

| Input | Use |
|---|---|
| Disc | Move the cursor, or steer the boat you've taken control of |
| 1–9 | Select an item (table above). The cursor fills with a preview; nothing is built or paid yet **[verified]** |
| 0 | Switch the disc between the cursor and the boat under the cursor; releasing a boat anchors it **[verified]**: the cursor must sit on the boat's cell |
| Enter | Starts setup from the title screen, confirms each setup number, and **confirms a build or a boat launch** **[verified]** |
| Clear | Clear digits during setup; pause during play (ColecoVision port; Intellivision unconfirmed) |
| Side buttons | While held, replace that player's gold number on screen: **Upper = total score, Lower-Left = census, Lower-Right = last round's score** **[verified]**. Gold itself is always on screen |

- **A build is three steps:** move the cursor onto a free square of your own island,
  press the item's key, then **Enter**. Gold is deducted and the building appears on
  Enter **[verified]**. Step 0 recorded "no Enter needed"; that was wrong (its
  schedule pressed Enter too, and the gold dropped only after it). Corrected in step 3.
- **The square built on** is `((Y − 4) >> 3, (X − 4) >> 3)` from the cursor's
  integer coordinates **[verified]**, 58/58 squares. Building on water or an occupied
  square fails.
- **Too little gold** gives a "razz" sound and nothing happens. **[manual]**
- **Boats** are placed automatically in your harbour, so the cursor doesn't need to
  move. **You can't launch a new boat while any boat sits in your harbour**, except an
  opponent's fishing boat, which a new PT boat sinks. **[manual]**
- **One cursor per player.** While you steer a boat you can't build, and the reverse.
  **[manual]**

### 2.3 Hazards (the computer controls these)

- **Rain clouds** water crops and can earn gold by passing over them. They have no fixed
  paths, but there are patterns. **[manual]**
- **Tropical storms** can help or destroy crops, and occasionally destroy a building or
  a boat. **[manual]**
- **Hurricanes** all **start in the upper left**. They sink moving fishing boats (an
  anchored boat may survive) and level other structures in their path with a 2/3
  chance. A faster hurricane does less damage. **[manual]** Hurricanes are 5× as
  destructive as tropical storms. **[RE]**
- **Schools of fish** wander at random. **[manual]**
- **Pirate ships** come and go at random, usually appearing first in the corners, and
  sink any fishing boat they touch. Only forts, hurricanes and (rarely) storms sink
  them. PT boats can only *block* them. **[manual]** Pirates never steer toward a
  parked PT boat on purpose. **[RE]**
- **Rebels** appear at the start of a round (never the first) when your people are
  unhappy, or when the opponent buys them. They destroy what they land on unless a fort
  covers that square. **[manual]**

### 2.4 Scoring — the exact rules **[RE], corrected in step 5**

From Joe Zbiciak's disassembly (he wrote jzIntv), via a blog summary. This runs once
at the end of each round, in this order. **Step 5 checked every formula against 240
real round results and 120 held-out ones; corrections are marked ✱** and the model is
`game/economy.py` (§7.6).

**1. Income**
```
gold += 4 × factories
      + 1 × fishing_boats
      + min(30, (schools + hospitals) × factories + hospitals)   # productivity bonus
      + 10                                                       # flat; not counted in GDP
round_GDP = everything above except the flat 10
          + gold earned during the round (rain over crops, fishing over fish)   ✱
```
Income is **exact** (360/360). The rain and fishing gold arrive during the round, not
in this payment, but they **do count toward GDP** ✱.

**2. Population**
```
fertility = 5.0% + 0.3%·crops + 0.3%·hospitals + 0.1%·houses − 0.3%·schools
            (no 4.0% floor: four schools gave 3.8% and the census followed it)   ✱
mortality = 2.1% − 0.3%·hospitals (floor 0.2%) + 0.1%·factories (ceiling 4.0%)   ✱ (not 1.1%)
pop       = min(9999, pop + pop·fertility − pop·mortality)
```
Within one person every time (360/360), exact ~72%: the game's integer arithmetic
carries something the model doesn't (tried: net vs separate, /100 and /10 scaling,
a carried fraction).

**3. Round score: four parts, each capped at 30, total capped at 100**
```
housing  = min(30, round(houses × 500 / (pop/100) / 3))                  ✱ rounded
gdp      = min(30, round(round_GDP × 100 / (pop/100) / 12))              ✱ rounded
food     = min(30, round((fishing_boats + crops) × 500 / (pop/100) / 3)) ✱ rounded
welfare  = schools + hospitals                       # 1 point each
```
✱ Each part rounds half up (the summary implied truncation), and `pop` is the census
**after** this round's growth, in whole hundreds. 353/360 exact; the other 7 are each
1 point low (all in rounds with a factory plus a school or hospital).

**4. Rebellion**
- A rebel is **added** if the score fell by more than 10 points, or is below 30.
- A rebel is **removed** if the score rose by more than 10 points, or is above 70.
- ✱ **Removal wins** when both hold; with no rebel to remove, nothing happens (no
  rebel is added either). An added rebel lands on a random square, sometimes one that
  already has rebels. All non-random cases matched.

**Other facts**
- Forts cover a **one-square radius**. They protect your own parked boats within one
  square, and *both* players' moving boats.
- Weather damage costs 0–101 people for each structure destroyed.
- **Each island has exactly 29 buildable squares.**
- The game logic runs as a **20 Hz timer tick**, in this order: weather → fish
  spawning → pirates → collisions → clock → status display → scoring.

**Bugs that matter to an optimiser**
- `(boats + crops) × 500` overflows a 16-bit word above **65**, and the food score goes
  **negative**.
- Earning more than **255 gold in one round** overflows.
- A boat can float off the bottom of the screen. Collision "nudge" code can push things
  across the left and right edges.
- The scoring delay loops were meant to advance the random number generator but don't.
  (Relevant to reproducibility: see §6.)

---

## 3. How this differs from Pac-Man

| | Pac-Man | Utopia |
|---|---|---|
| **Opponent** | The game itself | Another agent. Head to head is the main mode |
| **Game length** | Open-ended, until lives run out | Fixed: rounds × seconds, chosen at setup |
| **Hardware** | Arcade, Z80, 8-bit RAM, tile video RAM | Console, CP1610, **16-bit words**, needs the EXEC/GROM BIOS, BACKTAB (20×12 background cards) plus 8 sprites (MOBs) |
| **Input** | Hold one of 4 directions | Disc + 12-key keypad + side buttons, **two controllers**, and multi-step input sequences |
| **One action** | One instruction | Select → move → confirm → check it happened |
| **Score** | Read a BCD number | Published formula, partly hidden from players on screen |
| **Randomness** | Deterministic for a seed in lockstep | Weather, fish, pirates and rebel placement are random |
| **Spatial layer** | Route through a fixed maze | Lay out buildings on 29 squares; chase moving fish on open water |
| **Strategy depth** | Goal choice turned out to be arithmetic | The economy is arithmetic too, but the opponent isn't |

### 3.1 Three layers, three time scales

Pac-Man's best result was **the model picks the goal and code carries it out**. Utopia
fits that shape even better, but has a real-time layer that matters a lot.

| Layer | Owner | Cadence | Job |
|---|---|---|---|
| **Strategy** | LLM or code | about once a round | What to buy, how much gold to keep in reserve, whether to attack or defend, whether to cooperate against pirates |
| **Tactics** | code | on events | Where to place each item (fort coverage, rain patterns, hurricane lane), when to switch the cursor between building and fishing, where to put PT boats |
| **Motor** | code | every tick (20 Hz) | Move the cursor, enter key sequences, steer a boat onto fish, confirm each action took |

**The latency point, plainly.** Strategy can afford seconds. **Fishing can't, and
fishing is most of the income:** one stopped boat over a school earns up to ~60 gold in
a 60 s round, against 4 for a factory. Code does the fish-chasing.

**The cursor is shared.** Each second spent steering a boat is a second not spent
building. Deciding how to split the cursor's time is the interesting tactical problem,
and Pac-Man has no equivalent.

### 3.2 What carries over from Pac-Man

- The **Lua bridge**: MAME autoboot script ↔ Python over TCP, newline-delimited JSON.
  Lua does I/O only; Python decodes everything.
- The three wait mechanisms `block` / `pause` / `realtime`, and the trap that the frame
  notifier keeps firing while paused.
- **`AgentRunner`**: triggers, coercion, validation, failure handling, timing.
- **Out-of-process agents** over the same wire protocol, in any language.
- **Capability gating**: an agent can't launch until the facts it depends on are
  verified.
- The **probe method**: identify addresses by behaviour, cross-run agreement, and
  controls that rule out confounders.
- The **recorder** (JSONL with outcomes filled in after the fact) and **`eval`**
  (bootstrap intervals, required sample size, parallel workers).
- `runs/` layout, `clean`, `doctor`, `mock-handshake`.

---

## 4. Emulator

| | MAME (`intv`) | jzIntv | FreeIntv (libretro) |
|---|---|---|---|
| Accuracy | Adequate, unverified for Utopia | **Reference standard** | Known accuracy problems |
| Scripting | **Lua: reads RAM, sets inputs, frame-exact** | Debugger only (`-d`): breakpoints, memory inspection, no scripting | libretro API |
| Video recording | `-aviwrite` / `-mngwrite` built in | Unknown | Through the frontend |
| Reuse from Pac-Man | **Almost everything** | New bridge needed | New bridge needed |
| Already installed | 0.289 at `/opt/homebrew/bin/mame` | No | No |

**Decision: MAME.** It passed every step 0 check (§7.1). The jzIntv fallback below
is kept only in case a later accuracy problem turns up. If MAME runs Utopia wrongly in a way that matters, the right fallback is
probably a small stdin/stdout or socket shim around jzIntv rather than FreeIntv.

**You need to supply** the Utopia cartridge image plus the Intellivision `exec.bin`
and `grom.bin` BIOS (MAME's `intv.zip`). Like the Pac-Man ROM, they go in a
gitignored `roms/` directory.

---

## 5. Head to head

- **One emulator, two agents.** Each agent drives one controller and reads the same
  state. Agents connect through the out-of-process protocol, so either seat can be any
  language or model.
- **Real time is the fair contest.** In lockstep, a slow agent makes *both* players
  wait, which hides the cost of being slow. `realtime` at `--speed 1.0`, as in
  Pac-Man.
- **Swap seats.** The islands aren't identical (the hurricanes start in the upper
  left, which is nearer Player 1), so every pairing plays both sides.
- **What each agent may see.** RAM shows everything: both treasuries, the census, and
  last round's score, which human players only see by pressing a button. Decide whether
  an agent gets the opponent's hidden state. That makes a natural "perfect
  information" against "player's-eye view" experiment.
- **Measures:** win rate and Elo across a round-robin, plus score against a fixed
  opponent (do-nothing, and the ColecoVision-style computer player if we can get one)
  as a single-agent number.

---

## 6. Watching and recording

> **As built in step 7 (§7.8):** a window is the default for `play` (realtime, 1×);
> `--headless` for speed; `--lockstep --speed N` to watch a game fast without changing
> it; `--record out.mp4 [--speedup N]`; `replay RUN --speed N`; `render RUN --speedup N`.
> **Realtime matches replay identically**, so every MP4 is rendered after the match.
> The sketch below is the original plan.

Video is **opt-in**. Evaluation games produce no video; a person asks for it per match.
There are three viewing modes, chosen by flag when a match starts:

| Mode | Flag (sketch) | What happens | Cost to the match |
|---|---|---|---|
| **Headless** (default) | none | MAME runs with `-video none`. Fastest; used for evaluation | None |
| **Watch live** | `--watch` | MAME opens a visible window at `--speed 1.0`, so a person can watch the two agents play as it happens | Little or none: drawing a window at 60 fps is cheap. Verify it doesn't slow the match (step 0) |
| **Record** | `--record out.mp4` | Produces an MP4 of the match. Can be combined with `--watch` | Depends on method, below |

Watching live needs real time, which head to head already uses (§5). Optionally the
window can show each agent's current goal as on-screen text through MAME's Lua
rendering, so a viewer sees what each side is trying to do.

**The input log is always kept**, whatever the mode: every input for both
controllers, with its frame number. It's tiny, and the recorder does most of this
already. That keeps the MP4 option open **after** the fact: any match, including a
headless evaluation game that turns out to be interesting, can be rendered later.

**How an MP4 gets made**

1. **Render afterwards (preferred).** Replay the input log through the bridge **in
   lockstep** with `-aviwrite`, then convert with `ffmpeg` and optionally draw each
   agent's goal and plan as text over the video, the way the Pac-Man decision records
   already capture them. This keeps recording costs out of the live match, where
   timing is part of the contest, and works for any past match.
2. **Record live (fallback).** Run the live match with `-aviwrite`. Needed only if
   replay drifts (below). Measure how much it slows emulation; if it slows the match,
   record only showcase games this way, never evaluation games.

**What rendering afterwards depends on:** replay matches the live game only if the
game's randomness is fully determined by the inputs and their frame timing. The
disassembly notes a random number generator updated from timing loops, and the
Intellivision EXEC may seed from somewhere else. **Test this in the spike.** If replay
drifts, rendering afterwards is unavailable and `--record` has to mean live capture,
decided before the match starts.

MAME's own `-record` `.inp` files are another option, but it is unverified whether they
capture inputs that Lua sets through ioport fields.

---

## 7. Build order

Each step has a concrete definition of done, as in the Pac-Man project.

0. **Spike: choose the emulator.**
   - MAME boots Utopia.
   - Lua can read CP1610 memory, and we know whether that is `read_u16` and how the
     addresses map.
   - Both controllers' disc, keypad and side buttons can be bound and driven from Lua.
   - A visible MAME window at `--speed 1.0` runs at full speed with the bridge
     attached (watch live), and headless with `-video none` works too.
   - `-aviwrite` produces a watchable file, and we know how much it slows emulation.
   - Replaying a logged input stream reproduces the same game.

   **Done; all passed.** Results in §7.1.

1. **Port the bridge and the two-player handshake.** Each controller moves its own
   cursor, and RAM change tallies prove emulation is running.

   **Done; passed.** Results in §7.2.
2. **Game state machine:** title → setup (enter rounds and seconds by keypad) →
   round → end-of-round freeze → game over.

   **Done; passed.** Results in §7.3.
3. **RAM map:**
   - Gold, census, last score and total score for each player; round number and timer.
   - Then decode BACKTAB to get each island's 29 squares and what is on them.
   - Then the MOBs: cursors, boats, fish, pirates, clouds, storms.
   - Check Zbiciak's "Utopia Revealed!" thread first for real addresses (§9).

   **Done; passed.** Results in §7.4.
4. **Action layer:**
   - `build(item, square)` and `launch(boat)` as verified macros: input sequence,
     wait for the tick, confirm in RAM or BACKTAB, report the outcome.
   - `take_boat` / `anchor`, and a `steer_to(point)` primitive.
   - Measure the minimum timing between inputs, and whether disc and keypad inputs
     interfere.

   **Done; passed.** Results in §7.5.
5. **Economy model:** the §2.4 formulas in code, unit-tested against end-of-round
   results read from RAM. This is the arithmetic every agent above the baselines uses.

   **Done; passed.** Results in §7.6.
6. **Baseline ladder:**
   - `idle` (never acts)
   - `random-buyer`
   - `fixed-build-order` (the manual's tips: housing early, then a factory, a fishing
     boat in round 1, hospitals late)
   - `fisher` (one boat, chases fish the whole time, builds only between catches)
   - `greedy` (one-round lookahead on the economy model)

   **Done; passed.** Results in §7.7.
7. **Match harness:** two seats, seat swapping, a match report, and the three viewing
   modes from §6: headless by default, `--watch` for a live window, `--record` for an
   MP4. Plus a `render <match>` command that turns any past match's input log into an
   MP4.

   **Done; passed.** Results in §7.8.
8. **Strategy rungs:**
   - **8a.** A code-only planner with multi-round lookahead on the economy model. **Build it
     first; it is the control.** Plus out-of-process agents (folded in).
     **Done; passed.** Results in §7.9.
   - **8b.** Then LLM strategists over the same tactics and motor layers: Claude models, Jev,
     local Ollama models. **Haiku and its memory variants done** (§7.11); the 30-round
     results and the fishing control are §7.12. Other models: the current plan, §11.
9. **Tournament:** round-robin, Elo, confidence intervals, sample sizes from the
   measured variance.

### 7.1 Step 0 results (2026-10-14, MAME 0.289)

Scripts are in `spike/`: `driver.lua` replays a frame-stamped input schedule, takes
snapshots and hashes RAM; `run.sh` launches MAME with it; `probe_api.lua` and
`probe_mem.lua` list the API surface; `tile.sh` tiles snapshots for viewing.

| Check | Result |
|---|---|
| ROMs | `roms/Utopia_1981_Mattel.bin` (CRC `f9e0789e`) and `roms/intv.zip` (from archive.org's `emularity_bios_v1`); `mame -verifyroms intv` says good. Launch with `mame intv -rompath roms -cart roms/Utopia_1981_Mattel.bin` |
| Boots | Title → Enter → "TERM OF OFFICE" → digits + Enter → "TURN LENGTH" → digits + Enter → the islands. 10 rounds × 30 s worked |
| Memory | `manager.machine.devices[":maincpu"].spaces["program"]:read_u16(addr)` takes the **CP1610 word address directly** (no ×2). Verified against EXEC at `$1000` and the cartridge at `$5000`. 16-bit RAM (`$0200–$035F`) round-trips; 8-bit scratchpad (`$0100–$01EF`) keeps only the low byte |
| Controllers | Ports `:iopt_left_ctrl:handctrl:*` and `:iopt_right_ctrl:handctrl:*`, each with `DISC_DG` (16 directions: "Up", "Up-Up-Right", …), `KEYPAD` ("0"–"9", "Clear", "Enter", "Upper", "Lower-Left", "Lower-Right"). **Trap:** the disc defaults to *Analog* emulation, which ignores the digital fields; set each `OPTIONS` field's `user_value = 0` first. Both cursors then move independently |
| Watch live | Visible window (`-video bgfx -window -speed 1.0`) with the Lua driver attached ran at **100.00%** and produced exactly the same game state as headless |
| Headless | `-video none -nothrottle` runs at **~45× real time** |
| `-aviwrite` | Works headless and costs little (~35× real time). Uncompressed: **~575 MB per 70 s**, so delete after converting. `ffmpeg` → H.264 MP4 took ~1 s, 1.8 MB. MAME writes 188×240, so the render step must stretch to 4:3 |
| Replay | **Deterministic.** The same schedule gives identical RAM hashes at every checkpoint across two headless runs, an `-aviwrite` run and a live-window run. So MP4s can be rendered after the fact from the input log (§6) |

**Findings that change the plan**
- **The game is deterministic from power-on.** No hidden seed: identical inputs on
  identical frames give the identical game, weather and all. Randomness comes only
  from input timing. Shifting the title-screen Enter by **one frame** changed the game
  within a second. So the input log must record exact frame numbers, and evaluation
  can choose the "seed" deliberately (e.g. vary the frame of the title Enter) to get
  reproducible but varied games, which real time alone wouldn't give.
- A one-frame shift of a later key press changed nothing, consistent with the game
  polling input on its 20 Hz tick (every 3 frames). Worth confirming in step 4.
- ~~Builds need no Enter~~ **Wrong; corrected in step 3**: a build needs Enter. Gold is always on screen (§2.2 updated).

### 7.2 Step 1 results (2026-10-14)

Built as a uv project, stdlib only: `mame/bridge.lua`, and `src/agentic_utopia/`
with `config`, `cli` and `mame/{protocol,bridge,launcher,handshake,mock}`. 19 tests.

```
uv run utopia-agent doctor
uv run utopia-agent mock-handshake                      # no MAME
uv run utopia-agent handshake                           # watch live: window, realtime, 1.0x
uv run utopia-agent handshake --headless --mechanism block --speed 0   # fast
```

The handshake types setup on the left keypad (10 rounds × 30 s), then alternates idle
phases with phases holding one disc (L right, R left, L down, R up), sampling RAM
every game tick. Words that move only with one side's disc prove that controller
moves its own cursor. **Passed** both headless/lockstep and live/realtime.

**Changes from the Pac-Man bridge**
- Two sides (`L`, `R`), each with a held disc direction and one pulsed key at a time.
  Actions stay flat for the Lua parser: `l_disc`, `r_disc`, `l_press`, `r_press`.
- Frames come from `screen:frame_number()`, not a Lua counter, which falls behind in
  `realtime` because frames keep passing while Lua waits.
- **Every input change comes back frame-stamped** in the state packets and is written
  to `runs/<id>/inputs.jsonl`: the replay log §6 relies on.
- Port 8901 (Pac-Man uses 8900), so both projects can run at once.
- `snap` packet saves a PNG to `runs/<id>/snap/`.

**Leads for step 3** (cursor positions, not yet verified):
`$032F` / `$0330` = left cursor X / Y, `$0337` / `$0338` = right cursor X / Y. The
coordinate looks like the high byte of an 8.8 fixed-point word (left X went
`0x2a`→`0x44` moving right; right Y went `0x1c`→`0x08` moving up).

**Still to check** (step 7): that a log recorded in `realtime` replays to the same
game. Step 0 proved replay for scheduled inputs; realtime applies an action
between frames whenever it lands, which should be equivalent but is unproven.

### 7.3 Step 2 results (2026-10-14)

`tools/record_ram.py` recorded all of RAM every game tick through whole games
(2 × 30 s and 3 × 45 s). Labelling samples by decoded screen text, then searching
for words that track those labels, gave every stage from a handful of words:

| Address | Meaning | Values seen |
|---|---|---|
| `$018F` | Rounds chosen at setup | 0 until the rounds entry is confirmed |
| `$0190` | Turn length (s) | 0 until round 1 starts, a frame before the timer loads |
| `$018D` | Seconds left | setting → 1; stays 1 through the pause |
| `$018C` | 20 Hz tick within the second | 0–19 in play; frozen at 0 in the pause |
| `$018E` | Rounds completed | increments the moment a round ends |
| `$0191` | Flag | `0x4F` during setup, `1` at game over, else 0 (meanings inferred from timing) |
| `$028F–$0294` | BACKTAB row 7, cols 7–12 | spell "UTOPIA" on the title; tells title from boot |

Also verified: **BACKTAB decodes to the on-screen text** (bit 11 = GRAM graphic;
otherwise bits 3–10 = GROM card, ASCII − 32). The islands are GRAM cards, which is
where step 3 will look for the 29 squares.

**Built:** `game/memory_map.py`, `game/screen.py` (BACKTAB text), `game/machine.py`
(`GameView` + `GameMachine`, stages BOOT → TITLE → SETUP_ROUNDS → SETUP_SECONDS →
ROUND ↔ PAUSE → GAME_OVER, emitting `round_started` / `round_ended` / `game_over`),
`game/setup.py` (closed-loop setup: waits for each screen, types, confirms, checks RAM
took the number), and `utopia-agent phases`. 45 tests, including the machine run over
both real recordings.

**One stage needs history.** "Timer 1, tick 0, a round done" is the pause, but it is
also the first tick of a round's last second. The machine enters PAUSE only when
`$018E` increments.

**The seed is a setup parameter.** `--seed` is the frame on which Enter is pressed
on the title. It's the game's first input, so it fixes everything random that
follows (§7.1).

| Run | Result |
|---|---|
| 2 × 30 s, headless lockstep | PASS: rounds 30.08 / 30.05 s, pauses 3.48 s |
| 11 × 30 s (two-digit rounds) | PASS |
| 1 × 120 s (three-digit seconds) | PASS |
| 2 × 30 s, window realtime | PASS |

**Oddity:** 2 of 16 rounds ran 12 frames (0.2 s) long. Cause unknown; the timer
probably holds briefly during some event. Harmless for the state machine.

### 7.4 Step 3 results (2026-10-14)

Found by recording scripted games (`tools/record_ram.py --script`,
`tools/scripts/economy.txt`, `tools/boats.py`) and matching RAM against on-screen
ground truth: the side-button displays, the end-of-round SCORES / TOTALS screens and
annotated snapshots. Confirmed by `tools/survey.py`, which steers each cursor onto
every one of its 29 squares and plants crops: **29/29 built per island, cursor rule
58/58**. "Utopia Revealed!" still unread: Chrome needed a browser choice, and probing
answered everything.

**Per player** (8-bit RAM, 16-bit values little-endian; left first, then right)

| | Left | Right | Checked against |
|---|---|---|---|
| Gold (16-bit) | `$016B` | `$016D` | status line |
| Census (16-bit) | `$0165` | `$0167` | Lower-Left button; starts 1000 |
| Total score (16-bit) | `$015D` | `$015F` | Upper button, TOTALS screen |
| Last round's score | `$0161` | `$0162` | Lower-Right button, SCORES screen |
| Selected item (`0x14` = none) | `$0189` | `$018A` | key press → Enter |
| Count of item *n* | `$016F + 2(n−1)` | `$0170 + 2(n−1)` | every build |

**The map.** The islands are exactly BACKTAB's GRAM cells, 29 each (coast included,
all buildable). A square's card number is what's on it: 0 or 19–32 = empty land,
1–6 = that building, 7 = rebels. Boats at anchor are cards 8 (PT) and 9 (fishing)
on water cells; the card's colour gives the owner (dark green = left, red = right).

**Moving objects.** Eight 8-word records at `$031D` (one per sprite): attribute, type,
X, Y (8.8 fixed point), velocity, flags. Fixed slots by role:

| Slots | Type | Object |
|---|---|---|
| 0–1 | `$5D08` / `$5D11` | rain cloud / storm (tropical storm vs hurricane not yet told apart) |
| 2–3 | `$5CB5` / `$5CBC` / `$5CD3` | cursor / **controlled** fishing boat / **controlled** PT boat |
| 4–5 | `$5CFB` (`$5CEB` briefly) | pirate ship (`$5CEB` unidentified, perhaps sinking) |
| 6–7 | `$5CF2` | school of fish |

A boat is a sprite only while its owner steers it, in that player's cursor slot;
anchored, it's a background card again.

**Built:** `game/memory_map.py` (all of the above), `game/state.py` (`decode(words)` →
players, islands square by square, anchored boats with owners, moving objects,
cursors), and `UTOPIA_BRIDGE_RANGES` so bridge.lua ships `$0100–$01EF` and
`$0200–$035F` with every state packet. In realtime with full decoding every frame
the largest gap between packets was 2 frames. 53 tests.

**Economy observations for step 5:** income matched the formula where checked
(fishing boat: +1; flat +10). Round scores seen: one house + one fishing boat at
census 1000 scored 35 (the §2.4 formula gives about 32), so the second-hand
formulas need step 5's check.

**Not mapped yet:** storms vs hurricanes, the `$5CEB` object, crop ageing, forts'
coverage, rebels as a count (they're visible as card 7), and whether a boat over fish
shows in RAM.

### 7.5 Step 4 results (2026-10-14)

**Input timing**, measured with `tools/measure_keys.py` and `tools/measure_motion.py`
(lockstep, frame-exact; `tools/experiment.py` is the harness):

| Question | Answer |
|---|---|
| Shortest key press | ≤3 frames never registers; 4–5 depend on the 20 Hz tick phase; **≥6 always** (27/27). Macros use 8 |
| Key while the disc is held | **Ignored** (150 of 160 failed): the keypad and disc share lines. Release the disc first |
| Gap after releasing the disc | **None needed**: release and key in the same packet works |
| Item key → Enter gap | Any (0–8 frames all worked) |
| Digit while an item is selected | **Clears the selection** (every digit). Pressing the selected key again also clears it |
| Cursor speed | **0.3125 px/frame in all 16 directions** (true 16-way); starts ~7 frames after the disc; coasts ~0.94 px |
| Cursor range | Whole playfield for both players: X 8–160, Y 8–96 (it can hover over the other island) |
| Boat speed | ~0.19 px/frame (both kinds); boats can't enter land |

**Built:** `game/rules.py` (costs, keys, harbour cells), `motor/steer.py` (nearest of 16
headings, hysteresis, early release), `motor/commands.py` (`Build`, `Launch`,
`BuyRebels`, `TakeBoat`, `Anchor`, `SteerTo`), `motor/actuator.py` (a queue per side,
merged into one packet). Each command checks preconditions, drives the inputs under
the rules above, and confirms in RAM: a build by the count rising *and* the square
showing the building; a launch by the count; rebels by gold and a new rebel square on
the opponent's island; boats by the cursor slot's type. Prechecks fail without input
unless `attempt_anyway`, which exists to show the game refuses too.

**`utopia-agent actions`**: both players at once run 24 commands, 9 of them expected
failures (occupied square, opponent's square, too little gold, full harbour; some
attempted anyway). **All 24 as expected, both headless/lockstep and live/realtime.**
Builds take 1.4–2.8 s (mostly steering); a launch 0.3–0.6 s.

**Found along the way**
- Rebels land on a random square of the opponent's island, and **destroy what was
  there** (one run landed on the left player's housing).
- The game refuses building on the opponent's island, on an occupied square and
  without enough gold, exactly as the prechecks assume.

**Tests:** 69, including the macros run against a small simulated game that follows
the measured rules.

### 7.6 Step 5 results (2026-10-14)

`tools/economy_data.py` plays randomised build programs (each side buys whatever its
randomly weighted list wants next, on random free squares, through the step 4
macros) and records every round end: the state 6 frames before the round ends
(**the game scores on the frame the round ends**, so a snapshot at the event is
already after scoring), the state 20 frames after the pause ends (gold and census
land a few frames into the next round), and the gold earned during the round.
240 rounds (12 games) to fit, 120 more (6 games, new seeds) held out.

| Formula | Fitted (240) | Held out (120) | Corrections to the disassembly summary |
|---|---|---|---|
| Income | 240 exact | 120 exact | none |
| Population | 170 exact, 240 within 1 | 90 exact, 120 within 1 | base mortality **2.1%** not 1.1%; **no 4.0% fertility floor** |
| Round score | 234 exact (6 are −1) | 119 exact (1 is −1) | parts **rounded half up**; census **after** growth; GDP **includes gold earned in the round** |
| Rebellion | all deterministic cases | — | **removal takes priority** when both conditions hold |

The model counts what is **on the map** (squares, anchored boats), not the RAM
counts table, which doesn't drop when rebels or weather destroy a building.

The first score seen in step 3 (35, where the summary's formula said 32) is now a
test: one house and one fishing boat round to 17 + 1 + 17 = 35.

**Built:** `game/economy.py` (`Holdings`, `income`, `population`, `round_score`,
`rebellion`, `end_of_round`) and 9 tests over the 240-round fixture. 78 tests in all.

**Left open:** the ±1 in population and the occasional −1 in the score (the game's
exact integer arithmetic); the overflow bugs (implemented as the disassembly says,
unverified and far outside reachable play); weather damage to the census.

### 7.7 Step 6 results (2026-10-14)

**Fishing, measured first** (`tools/measure_fish.py`): a boat stopped about 3 px
from a school (just to its left) earns **1 gold every ~158 frames (≈2.6 s)**, not
the manual's 1 per second. Fish move at 0.09–0.19 px/frame, about boat speed, and
sometimes jump elsewhere. **A pirate that reaches a fishing boat sinks it**: the
cursor slot shows type `$5CE4` (now decoded as `sinking_boat`), then the cursor
reappears at its start with the boat gone. A boat can also wander onto the status
line (row 11), where it **can't be anchored**; `Anchor` now steers back up first.

**Built**
- `agents/base.py`: an `Agent` is asked for its next motor command whenever its side
  is idle in a round, with an `Observation` (state, round, timer, setup). Long
  behaviours are long-running commands with a stop condition, so agents never need
  per-frame control.
- `motor.commands.ChaseFish`: follows the nearest school, stops alongside, flees any
  pirate within 20 px, ends on the agent's stop condition or when the boat is lost.
- `agents/baselines.py`: `idle`, `random-buyer`, `fixed-build-order`, `fisher`,
  `greedy` (one-round lookahead on the step 5 model). All build on the free square
  nearest the cursor (random-buyer: a random one), since steering is most of a build.
- `play.py` and `utopia-agent play --left A --right B`: one match, every command
  logged with its outcome; `utopia-agent agents` lists them.

**First matches** (10 × 30 s, seed 400, one game each, headless; left score first)

| Left | Right | Score | Notes |
|---|---|---|---|
| greedy | idle | 486–0 | 11 builds, no failures |
| random-buyer | idle | 436–0 | |
| fixed-build-order | idle | 413–0 | slow: housing + boat leaves 15 gold and 11 income a round |
| fisher | idle | 466–0 | |
| random-buyer | fixed-build-order | 444–377 | |
| fixed-build-order | fisher | 399–467 | |
| fisher | greedy | 513–493 | 412–490 before the anchoring fix |
| greedy | fixed-build-order | 490–361 | |
| random-buyer | greedy | 391–490 | |
| fisher | random-buyer | 490–441 | one boat lost to a pirate, replaced |

Every baseline beats idle, and greedy and fisher beat the rest. **These are single
games on one seed and seat**, so they show the agents work, not a ranking; seat
swapping, many seeds and confidence intervals are step 7. A realtime match in a
window (greedy vs fisher, 3 × 30 s) ran cleanly: 142–142.

**Idle scores 0 every round** and its island fills with rebels: below 30 adds a
rebel each round.

**Tests:** 90, including the agents' decisions from hand-built states.

### 7.8 Step 7 results (2026-10-14)

**Realtime replay, the question everything hung on.** `bridge.lua` gained a replay
mode (`UTOPIA_BRIDGE_REPLAY`): every input field is set from a match's
`inputs.jsonl` on the frame it was logged, and Python only watches. Matches now save
RAM checkpoints (a fingerprint every 30 frames) to compare against.
- Lockstep matches replayed identically at once.
- **Realtime matches first diverged** (RAM differed from frame 420, right after the
  title Enter). Shifting every logged input one frame earlier made the replay
  identical. Cause: in realtime, inputs applied while waiting run on MAME's UI update
  tick, where the screen's frame counter already reads one more than the frame the
  input lands on. **Fix in `bridge.lua`:** inputs applied from the realtime wait are
  stamped `frame − 1`.
- After the fix, realtime matches replay identically, headless (85/85 checkpoints)
  and in a window (77/77, 267 inputs), as do lockstep games watched at 4× (699/699).

**Seeds.** Adjacent title-Enter frames sometimes give the *same* game (402 = 403,
407 = 408; 11 distinct games from 13 frames), so series seeds are spaced 5 apart.

**Built**
- `play` gains `--lockstep`, `--speed N`, `--record OUT.mp4`, `--speedup N`. Realtime
  at a speed other than 1× prints a warning: each agent's thinking costs that many
  times more game frames.
- `replay RUN [--speed N] [--headless]`: plays a past match back in a window at any
  speed, and reports whether it was the same game.
- `render RUN [--speedup N] [-o OUT]`: replays headless with `-aviwrite`, converts with
  ffmpeg to 960×720 (4:3) H.264, sped up with `setpts`, with a **subtitle track of each
  agent's commands** from the command log, then deletes the AVI. A 78 s realtime match
  became a 19 s, 0.7 MB video at 4×.
- `series A B [--seeds K] [--realtime]`: each seed played twice with seats swapped;
  writes `series.json` and `report.txt` (record, mean score, mean margin with a ~95%
  interval, which seat won).

**Streaming render (added after the step).** A 30 × 60 s game took ~13½ minutes to
render and ~18 GB of scratch disk, because `-aviwrite` writes MAME's uncompressed
video (~575 MB a game-minute) before ffmpeg starts. A pipe doesn't work (MAME patches
the AVI header at the end; ffmpeg can't read the placeholder from a stream). Instead
`bridge.lua` records in 1800-frame segments (`UTOPIA_BRIDGE_SEGMENT_FRAMES`, via
`video:begin_recording`/`end_recording`); Python converts each finished segment in
parallel and deletes it, holding the lockstep replay if more than 4 are waiting, then
joins the chunks without re-encoding. **Each segment after the first opens with a
repeat of the previous one's last frame** (measured against a continuous recording:
dropping it makes all 4565 frames equal), so it is trimmed. Same game: **78 s, at
most ~500 MB scratch**, replay identical.

**Round logs for graphs.** Every match's `result.json` records, per round and side,
the round score, total, gold and census; from step 7 on it also records holdings
(buildings, boats, rebels on the map). Anything finer can be recovered from any past
match by replaying it, since replays are exact.

**First series:** greedy vs fisher, 5 seeds × both seats, 10 × 30 s, lockstep:
**greedy 8–2**, mean margin +69 points (~95% interval +25 to +113). The left seat won
7 of 10, a first hint of the seat asymmetry §5 expected; step 9 should measure it
properly.

**Decisions taken** (proposed before the step, accepted with "do it"): code-only series
run in lockstep; evaluation games are 10 × 30 s; agents keep full RAM visibility;
out-of-process agents wait for step 8.

**Tests:** 96.

### 7.9 Step 8a results (2026-10-14)

**Decisions** (the user's): out-of-process agents folded into 8a; the planner
maximises its own total score; "done" means beating greedy in the 10 × 30 s
evaluation format.

**Crop survival, measured first** (`tools/measure_crop_survival.py`, 27 crops over 3
seeds): crops don't last a fixed ~3 rounds. **A third die at the end of their first
round**; the rest mostly last 3–5 rounds (lived 1 round: 9, 2: 1, 3: 4, 4: 5, 5: 5,
6: 2, longer: 1). Several die in the same instant, which suggests weather. The
planner's simulator tracks crops by age as expected counts on this curve.

**The planner** (`agents/planner.py`): at each round start it tries every set of up
to 5 purchases it can afford (buying nothing included), simulates the rest of the
game for each with the step 5 model, and buys the best set. Results in simulation,
10 × 30 s:

| Follow-up policy in the simulation | Simulated total | vs greedy (488) |
|---|---|---|
| greedy (depth 1) | 490 | +2 |
| the depth-1 planner (depth 2) | **528** | **+40** |

Depth 1 failed because greedy never saves, so every plan that needs saving looked
bad. Depth 2 found one: save in round 3 for a second house in round 4, crops for
food, low population. Depth 2 costs at most 0.6 s per decision at 10 rounds but
minutes at 30, so the planner uses it only in the last 12 rounds.

**Live series, planner vs greedy** (10 seeds × both seats, 10 × 30 s, lockstep):
**planner 20–0**, mean 527 to 488, margin **+39.3** per game (95% interval +33.1 to
+45.5). The simulator predicted +40: the model is accurate enough that what the
planner plans is what it gets. **Done criterion met.**

**Out-of-process agents** (`agents/wire.py`, `agents/external.py`): the agent wire
protocol v1, newline-delimited JSON over TCP (hello → start → observe/command/result
→ bye). `play` and `series` accept `cmd:<command>` for either seat. In lockstep the
host waits for each answer; in realtime it asks without blocking, so a slow agent
never stalls the other seat. Malformed replies, timeouts and hang-ups become logged
protocol problems, not crashes. Examples: `examples/random_agent.py` (standard
library only) and `examples/builtin_agent.py NAME` (any built-in agent, out of
process). **Fidelity check:** the planner out of process vs greedy, seed 400, played
the same game as in process: 690/690 RAM checkpoints and the same 156 inputs (only
their order within a frame differed). It also ran cleanly in realtime.

**Docs:** `AGENTS.md` has the planner and the protocol in the same format as the
baselines. **Tests:** 124.

### 7.10 What agents may see (2026-10-14)

The user asked how big an advantage the agents' full view of RAM gives over what a
player could see. **Measured: none, for every agent so far.**

**What a player can see:** the whole screen at all times (both islands, boats, rebels,
fish, pirates, clouds, the clock and rounds left, and *both* players' gold on the
status line), plus their own score, last round's score and census on demand (side
buttons). Not the opponent's score, census or last score, nor internals such as crop
ages.

**What the agents read** (every field access in `agents/`): own gold, census, last
score and total; the map; boats; cursors; fish and pirates. **Nothing of the
opponent's.**

**Check:** a player's-eye filter (`agents/base.player_view`) blanks the opponent's
census, scores, counts and selected item. Planner vs greedy (seed 400) played under
both views: **690/690 RAM checkpoints identical**, and identical to the original
series game. Fisher vs random-buyer: **706/706 identical**.

Remaining edges a bot has over a person are not information but reflexes: it reads
its own census without pressing a button, sees sub-pixel positions, and reacts within
a frame. Those belong to the motor layer, not to strategy.

**Decision:** the player's-eye view is now the default (`--view player` on `play`,
`series`, `bestof`); `--view full` remains for experiments. LLM strategists (step 8b)
get the player's-eye view.

### 7.11 Step 8b: fishing fix, memory, and the Haiku series (2026-10-14)

**The right seat couldn't fish.** Gold accounting on the first memory experiment
showed boats out for whole rounds earning 0. A probe fishing every round showed why:
the right harbour (row 4, col 18) opens only upwards and along the screen edge, and
`ChaseFish` steered straight at the fish, so a boat aimed at fish to its lower left
pushed into the coast and never left (seed 400: 0 gold in 6 rounds). The left harbour
happens to open towards open water. **Fix:** `motor/water.py` routes boats over water
cells (straight if the line is clear of land, else the shortest cell path, taking the
farthest point in clear sight), picks the school nearest by water, flees pirates
never into land, and aims within the reachable sea. After: 54 gold in the same 6
rounds. Over 16 ten-round probes (4 seeds × both seats) a boat out all round averages
**4.5 gold a 30-second round** (0–11), not the 11 the prompt claimed; the prompt now
says 4–5. Ignoring schools beyond the edges made no measurable difference (4.6 vs 4.5).

**haiku-memory** (`agents/haiku_memory.py`; AGENTS.md): one conversation per game,
and a playbook rewritten after each game. The first experiment (seeds 400–420) went
5–5, and its playbook flip-flopped on single games. Now the code keeps a ledger of
every game (`games.jsonl`) and the reflection must weigh it, not reverse recent
changes without stronger evidence, and tag each lesson with its evidence. The first
playbook is archived (`agent_memory/archive/`): it learned "fishing is unproven"
from the bug.

**Series after the fix** (vs code-planner, seeds 500–545 × both seats, 10 × 30 s, lockstep):

| Agent | Record | Margin | 95% interval | Fishing gold a game | Cost |
|---|---|---|---|---|---|
| haiku | 14–6 | +19.1 | +5.3 to +33.0 | 45 | $0.08 |
| haiku-memory | 14–6 | +11.1 | −6.3 to +28.4 | 38 | $0.11 |

Haiku now beats the code-planner reliably, by fishing. Memory gave a steady, evidence-
tagged playbook (20 versions, nothing reversed; it does misquote some ledger numbers,
e.g. seat counts adding to 21 games) but no extra score.

**haiku-memory-2** (`agents/haiku_memory2.py`): memory split by kind after MongoDB
Agent Engine's memory types: facts computed by code (`facts.json`, semantic), Haiku's
rules citing them by label (`rules.md`, procedural), and every round recorded
(`rounds.jsonl`, episodic), with the 3 most similar past rounds added to each
decision. Same seeds: **17–3, +31.8 a game (+15.2 to +48.3)**, $0.10; +21.2 over its
first 10 games and +42.3 over the last 10. Paired against plain haiku: ahead in 14 of
20, +12.6 a game, interval −8.2 to +33.4, so better is likely but not yet shown.

**haiku-memory-3** (`agents/haiku_memory3.py`, `agentengine-memory/`): haiku-memory-2
on MongoDB Atlas Agent Engine's memory SDK, local mode. Same seeds: **13–7, +7.3
(−7.7 to +22.3)**; against haiku-memory-2 game by game −24.4 (−44.6 to −4.3); +14.0
over its first 10 games, +0.6 over the last 10. Retrieval (`build_context`, Voyage
vector search) returned rounds that read alike more than situations that were alike
(same round number 57%, 23 gold apart on average) and mostly facts (12 of 14
memories a round). Extraction added only episodic summaries. Preview workarounds in
AGENTS.md. Agent calls $0.15; extraction on the same Anthropic key.

**haiku-memory-3a** (Agent Engine left to link decisions to consequences): each game ends
with a result turn (final score and every round's result) answered by Haiku's
reflection. Getting Agent Engine's extraction to run on full games took four fixes,
found one at a time: session IDs must be unique across scopes (the server keys each
session's turn counter by org and session ID only; reused IDs stopped all snapshots);
a snapshot takes only whole user/assistant exchanges; per-type extraction prompts are
silently ignored by the local server; and claude-haiku-5-5 as the extraction model
ran out of output budget on full games (it thinks by default), so extraction runs on
claude-sonnet-5. With Sonnet it extracts one accurate episode per round, outcomes one
round ahead, and in a 30-round game also facts that link decisions to results, but
large snapshots still fail and retry. **Cost: about $1.05 of extraction per 30 x 60
game** (credits $23.04 to $21.98), against about $0.015 for the agent.

**The 30-round timeout bug (all Haiku agents):** the 25 s decision limit covered the
code-planner's suggestion as well as the Haiku call; in the last 12 rounds of a
30-round game the planner alone took longer, and the fallback was an empty plan, so
rounds 19-27 bought nothing (lost 2,065-2,269). Fixed: the suggestion is kept, the
limit counts only the Haiku call, and lockstep has no limit. Check game, plain haiku
vs code-planner, 30 x 60, seed 500: **won 2,312-2,301**, 0 fallbacks, 6.4 minutes,
$0.015, fishing 230 gold over 17 rounds.

### 7.12 Long games, and the planner that fishes (2026-10-19)

**30 × 60 s against code-planner** (5 seeds × both seats, seeds 500–520, lockstep,
2026-10-15; one haiku game re-run, below):

| Agent | Record | Margin | 95% interval | Median | Rounds 1–10 | 11–20 | 21–30 |
|---|---|---|---|---|---|---|---|
| haiku | 3–7 | −36.1 | −126 to +54 | −38 | +30 | −47 | +1 |
| haiku-memory-2 | 4–6 | −115.7 | −347 to +115 | −31 | +44 | −80 | −79 |
| code-planner-fish | **8–2** | **+51.8** | −100 to +203 | **+126** | | | |

(The rounds columns are the mean score gap over those rounds.) The Haiku edge from
10-round games is gone in 30-round ones. **Both LLMs win the first ten rounds and
lose the next ten**, before the code-planner turns to two-level plans (round 19 on),
so it isn't the planner's deeper search.

**Why: schools, and so population.** Across the 19 completed games, the LLM's school
count minus the planner's at round 20 correlates **+0.83** with the final margin, and
its census lead −0.61. haiku-memory-2's three blowouts (−635, −764, −269) ended at
census 2,300–2,700 against about 1,400, with 2–9 schools against 10–11. Its reasons
show the mistake: "a house is worth about 11 housing points every round … which beats
a factory or school", one round's arithmetic that ignores that a school slows
births (−0.3% each) and the planner's compounding. Its rules nudged it there: "buy
the third house before factories or schools", tagged `[untested]`, and "rebuy a lost
boat as soon as gold allows, ahead of factories and schools". In 60-second rounds
pirates sink far more boats (23 in 10 games, against 8 in 20 short games), and the
game that lost 6 spent 125 gold rebuying them in rounds 5–12. code-planner-fish's
one loss (−578) is the same story with no LLM: 8 boats bought, 3 schools by round 20,
census 2,026.

**The crashed game.** Both the original (round 26) and the first re-run (round 19)
ended with `BridgeClosed: Broken pipe`: the bridge's 300 s guard against a dead peer
fired. The first time one Haiku API call took **610 s**; the second, round 19's
two-level plans were computed twice in one process (the code-planner's and the
planner advice of the Haiku seat) on a machine with load 45. **Fixed:** lockstep now
waits up to 30 minutes (realtime keeps 300 s), and each API attempt times out after
120 s, so a hung call falls back to the planner. The clean re-run: code-planner
2,257, haiku 2,034, no fallbacks, $0.016. (The original had haiku ahead after round
25, but Haiku's answers vary run to run, so the re-run is a different game.)

**code-planner-fish** (`agents/planner.py`, AGENTS.md): the code-planner with the
fishing gold it expects in its simulator (0.21 gold a second for the round less 8 s:
4.6 a 30 s round, 10.9 a 60 s round, from haiku-memory-2's measured facts), fishing
after every round's purchases as the Haiku strategists do. With no fishing gold the
simulator is unchanged: code-planner against greedy, seed 400, replayed every RAM
checkpoint and all 156 inputs of the step 7.10 game.

**10 × 30 s, against code-planner** (seeds 500–545 × both seats, run twice with
identical results): **14–6, +24.4 a game (+8.1 to +40.7)**, mean score 548 to 524.
Paired game by game with the Haiku series on the same seeds and seats:

| Agent | Its margin | vs code-planner-fish, game by game | Ahead in |
|---|---|---|---|
| haiku | +19.1 | −5.2 (−21.4 to +10.9) | 10 of 20 |
| haiku-memory | +11.1 | −13.3 (−34.2 to +7.5) | 9 |
| **haiku-memory-2** | **+31.8** | **+7.3** (−13.7 to +28.4) | **13** |
| haiku-memory-3 | +7.3 | −17.1 (−39.2 to +5.0) | 6 |
| haiku-memory-3a | +15.9 | −8.4 (−32.6 to +15.7) | 10 |

At 30 × 60: haiku −87.9 against code-planner-fish (ahead in 3 of 10), haiku-memory-2
−167.5 (ahead in 2).

**What this shows.** Plain haiku's whole lead over the code-planner is fishing: a
code agent that fishes does as well (+24.4 against +19.1). Only haiku-memory-2, the
LLM *with memory*, is ahead of the fishing planner, and not yet clearly. In long games
neither LLM is ahead of anything. So the memory question in §11 is now sharper:
code-planner-fish is the control to beat, and the gain to prove is the one
haiku-memory-2 shows over plain haiku.

**Pirates are the fishing planner's weakness too.** In the 7 short games where its
first boat survived it won by +62 a game; in the 13 where it rebought, +4.

**Harness fixes:** `series --parallel N` plays N games at once (refused for memory
agents, which share a folder); and two runs started in the same second no longer
share a run folder (the first 30 × 60 attempt wrote into the 10 × 30 series' folders
and was thrown away; its scores were unaffected and were re-run anyway).

---

## 8. Concerns and risks

**Emulator and input**
- **MAME's accuracy on Utopia is unknown.** jzIntv is the trusted reference, and MAME
  may get timing or behaviour subtly wrong. If our scores don't match the published
  formula, the emulator is a suspect, not just our decoder.
- **Controller input may alias.** The Intellivision controller reports the disc and
  keypad on shared lines, so pressing a key while touching the disc can read as a
  different input. That's why the motor layer sends one input at a time.
- **The game's timing for inputs is unknown.** It may drop a key pressed too soon after
  another, or need the key released first. Pac-Man already taught that inputs have to
  be re-applied every frame. Expect similar surprises.
- **16-bit memory.** The CP1610 is word-addressed, and parts of the memory map are only
  8 or 10 bits wide. Pac-Man's `read_u8` assumptions won't carry over unchanged.

**Measurement**
- **Real time destroys reproducibility, but only through the agents.** The emulator
  and game are deterministic (§7.1), so the only variation is *when* agents act. A
  real-time agent's timing jitter will still diverge games within seconds, so the
  same starting point won't give the same game twice. Separating two agents will take
  many more games than Pac-Man's 100–250 per arm. Throughput is bounded by real time:
  a 15 × 60 s game is ~16 minutes, so **short games (e.g. 10 rounds × 30 s) for
  evaluation** and long ones for showcase.
- **Seat asymmetry** (hurricanes start in the upper left) could pass for a skill
  difference. Swapping seats is mandatory, not optional.
- **The economy is published, so a code planner may be very hard to beat.** The
  Pac-Man result, where the code control won, could repeat here more strongly. That is
  a legitimate finding, not a failure. The LLM's best chance is probably in the
  adversarial and cooperative parts (rebels, harbour blocking, joint pirate defence),
  not the build order.

**Facts**
- **Some sources disagree.** The ColecoVision manual describes a computer opponent and
  side-button behaviour that may not exist on Intellivision. The 1981 keyboard page and
  the ColecoVision manual give different orders for a build. Everything gets verified
  in the emulator, not taken from the page.
- **The disassembly numbers are second-hand.** They come from a blog summary of a forum
  thread. They should be checked against the RAM before the economy model trusts them.
- **Overflow bugs** (food above 65 crops plus boats, income above 255) are real
  boundaries an optimiser could stumble into, or exploit deliberately. Decide which we
  allow.

**Practical**
- **Legal and ROM supply.** The cartridge and BIOS are copyrighted and not
  distributed. Same arrangement as Pac-Man.
- **Pac-Man isn't finished.** This project should take what has stabilised there
  rather than chase it. Fixes made in one project won't reach the other automatically
  until something is extracted into a shared library.

---

## 9. Open questions

- **Opponents:** is the main event LLM vs LLM, or is each agent scored against fixed
  baselines with head to head as the showcase?
- **Game length** for evaluation, against the default 15 × 60 s for showcase games?
- **Information:** may an agent see the opponent's gold, census and score from RAM?
- **Streaming:** is a local MAME window enough for watching live, or will matches
  ever need streaming to other people (e.g. Twitch, a shared screen)?
- **Models in scope:** which Claude models, Jev, which local Ollama models?
- **Overflow bugs:** allowed to exploit, or out of bounds?
- **The ColecoVision port's computer opponent:** worth running as a separate baseline
  in MAME's ColecoVision driver? It's a different game build, so its results wouldn't
  be directly comparable.
- **"Utopia Revealed!" thread:** it returned HTTP 402 to automated fetching. Read it in
  a browser for RAM addresses before probing from scratch.

---

## 10. Sources

**Game and rules**
- [Utopia (1981 video game) — Wikipedia](https://en.wikipedia.org/wiki/Utopia_(1981_video_game))
- [Utopia instructions — Blue Sky Rangers / Intellivision history](https://history.blueskyrangers.com/instructions/utopia.html): costs and hazards; its key mapping is for a PC keyboard re-release
- [Utopia manual, ColecoVision release by Team Pixelboy (PDF) — cvaddict.com](https://cvaddict.com/manuals/utopia.pdf): the keypad layout, setup, tips and hazards
- [INTV Funhouse — Utopia](http://www.intvfunhouse.com/games/utop.php)
- [BRIEF: Utopia (1981) — zeitgame](https://zeitgame.net/brief-utopia-1981/)
- [Internet Archive — Intellivision: Utopia](https://archive.org/details/intv_Utopia_1981_Mattel)
- [Don Daglow — Wikipedia](https://en.wikipedia.org/wiki/Don_Daglow)

**Disassembly and scoring**
- [Utopia's Secrets Revealed — Intellivision Revolution (2012)](https://intellivisionrevolution.wordpress.com/2012/05/06/utopias-secrets-revealed/): the formulas in §2.4
- [Utopia Revealed! — AtariAge Intellivision Programming forum](https://forums.atariage.com/topic/197259-utopia-revealed/): Joe Zbiciak's original thread; not yet read in full

**Emulators**
- [jzIntv — Spatula City (Joe Zbiciak)](http://spatula-city.org/~im14u2c/intv/)
- [Introducing jzIntv's Debugger — Intellivision Wiki](https://wiki.intellivision.us/index.php/Introducing_jzIntv's_Debugger)
- [Intellivision emulators — Emulation General Wiki](https://emulation.gametechwiki.com/index.php/Intellivision_emulators)
- [FreeIntv — SourceForge](https://sourceforge.net/projects/freeintv/)

**Sibling project**
- [`../agentic-pac-man`](../agentic-pac-man): `ARCHITECTURE.md`, `AGENT-LADDER.md` and `DESIGN.md`

---

## 11. Previous plan: does memory help whatever the model? (2026-10-19)

The plan the project followed until 2026-10-20; §11.1 logs the work done under it.
What it found, and the plan that replaced it, are in §12.

### The research question

Does agentic memory make an agent play better, **whatever the model underneath**?
Proving it needs memory against no memory on the **same model, seeds and seats**, for
**more than one model**, with enough games for an interval clear of zero, against a
control that is hard to beat.

### Where it stands

**The control is code-planner-fish**: the code-planner plus fishing. It beats the
code-planner 14–6 (+24.4) at 10 × 30 s and 8–2 (+51.8) at 30 × 60 s (§7.12), and it
matches plain Haiku, whose whole lead over the code-planner was fishing.

Each agent compared game by game with code-planner-fish (10 × 30 s, seeds 500–545,
both seats). The Haiku agents played the code-planner, not code-planner-fish, so
these comparisons are indirect; step B plays them against code-planner-fish directly.

| Agent | Memory | Gain over code-planner-fish | 95% interval | Ahead in |
|---|---|---|---|---|
| haiku | none | −5.2 | −21.4 to +10.9 | 10 of 20 |
| haiku-memory | one playbook | −13.3 | −34.2 to +7.5 | 9 of 20 |
| **haiku-memory-2** | measured facts, cited rules, similar rounds | **+7.3** | −13.7 to +28.4 | **13 of 20** |
| haiku-memory-3 | on Agent Engine | −17.1 | −39.2 to +5.0 | 6 of 20 |
| haiku-memory-3a | on Agent Engine, with outcomes | −8.4 | −32.6 to +15.7 | 10 of 20 |
| code-planner-fish-memory | its own fishing numbers, no model | −7.9 | −19.1 to +3.3 | 30 of 64 |

- **At 30 × 60 s** (10 games each): haiku −87.9 and haiku-memory-2 −167.5 against
  code-planner-fish. Both LLMs lose long games through too few schools and a
  runaway population (§7.12).
- **Memory against no memory, same model** (Haiku, both against the code-planner):
  haiku-memory-2 is +12.6 a game better than plain haiku at 10 × 30 s, ahead in 14 of
  20, interval −6.9 to +32.1. At 30 × 60 s it was −79.6 over 10 games, too few to say.
- **The model-free arm learned nothing new.** What it measured (0.20–0.22 gold a
  second out fishing, 22–23 seconds out a round) is what code-planner-fish already
  assumes, because those constants came from haiku-memory-2's facts. A fair test has
  to start from not knowing (step A2).

**In short:** memory has helped once, with haiku-memory-2's design, and not yet
clearly. Memory that only relearns what the agent already knows adds nothing.

### The plan

| Step | What | API cost | Time | Status |
|---|---|---|---|---|
| 1 | 30 × 60 write-up, the crashed game, tidy this file | $0.02 | — | **done**, §7.12 |
| 2 | code-planner-fish, the control | none | — | **done**, §7.12 |
| A | Fishing-advisor agents (`-fa`), population facts, model-free memory arm, local models via Ollama, analysis tool, anchor fix | none | — | **done**, §11.1 |
| **S0** | **Memory switches:** each kind of haiku-memory-2's memory (`conversation`, `facts`, `rules`, `rounds`) on or off by spec, on any model; copies learn side by side; Ollama answering 4 requests at once | none | — | **done**, §11.1 |
| **S1** | **Local pilot:** arm 0 (no memory) against arm 5 (all four kinds) on qwen3.6:35b-a3b, ~8 games each. Does it depart from the advice at all, and do the arms differ? | none | ~1–2 h | **next** |
| **S2** | **Local screen of memory types**, if S1 shows departures: arms 0, 1, 3, 5 (below), 2 copies × 16 games each, against code-planner-fish | none | ~one night | after S1 |
| **I** | **Decision-impact memory:** link decisions to what followed (measured) and to what they were worth (simulated), from every logged game; store in Agent Engine as `decision_impact`, retrieved by situation tags; then a fifth memory switch, `impact` | none to build; ~$0.30 an arm to test on Haiku | — | **built and tested** (§11.1): no measurable gain with code-planner-fish advising, which Haiku follows in 85–90% of rounds |
| **A2** | **Learning from not knowing:** code-planner-fish-memory starts expecting no gold from fishing; 4 copies × 16 games against code-planner-fish. With memory it should discover fishing; without memory it never would | none | ~30 min | **next** |
| **B** | **Haiku:** the winning memory types from S2 against no memory (4 copies × 16 games an arm), against code-planner-fish, 10 × 30 s, paired by seed and seat | ~$0.30 an arm | ~1 h | after S2, needs approval |
| C1 | **Local model:** the same pair on qwen3.6:35b-a3b, 32 games an arm | none | ~8 h, overnight | ready |
| C2 | **Sonnet 5.5:** the same pair, ~40 games an arm, after one game to measure cost | ~$8–12 | ~1.5 h | after B |
| D | **Long games:** the four arms of the first Haiku test (§11.1) at 30 × 60 s, 4 copies × 8 games an arm (seeds 800–875), against code-planner-fish | ~$2–3 | ~2½–3 h at 8 games at once | **done** (2026-10-20, $2.36; §11.1) |
| **L** | **Long learning curve:** haiku-memory-4 alone, 8 copies × 16 games in a row at 30 × 60 s; does its margin against code-planner-fish rise with games played? (below) | ~$2.30 | ~2½–3 h | **done** (2026-10-20, $3.10; §11.1) |
| **B2** | **Memory on another model:** claude-memory-2 with and without memory (`[]`), on Haiku 5.5 and on Sonnet 5.5, advised by code-planner, 4 copies × 16 games an arm at 10 × 30 s against code-planner-fish (seeds from 3000 + 100·(copy−1)); paired by seed and seat. Dry run: Sonnet $0.055 a game, 2 s a decision, departing from the advice in 75% of rounds | ~$9–10 | ~2 h | **done** (2026-10-20, $3.21, 40 min; §11.1) |
| 3 | Why long games flip | none | — | started (§7.12): schools, population, pirates |
| 4 | Adversarial play: PT boats, harbour blocking, smarter rebels | some | — | after the memory result |
| 5 | haiku-memory-3 retrieval with numeric filters | small | — | open |
| 7 | Step 9 tournament: round-robin, Elo, intervals | depends | — | open |

**Memory types screened** (S2; each a spec of haiku-memory-2-fa):

| Arm | Spec | Within the game | Across games |
|---|---|---|---|
| 0 | `haiku-memory-2-fa[]` | summary of its last 4 rounds | none |
| 1 | `haiku-memory-2-fa[conversation]` | the whole game as one conversation | none |
| 2 | `haiku-memory-2-fa[facts]` | summary | facts measured by code |
| 3 | `haiku-memory-2-fa[facts,rules]` | summary | facts and its own rules citing them |
| 4 | `haiku-memory-2-fa[rounds]` | summary | the 3 most similar past rounds |
| 5 | `haiku-memory-2-fa` | conversation | everything (haiku-memory-2) |

Arms 0, 1, 3 and 5 first (the biggest questions); 2 and 4 if they're needed to tell
which of facts, rules or rounds does the work. The reason for screening types before
models: the one clean result so far is about type, not model. haiku-memory-3 had
haiku-memory-2's content and model, retrieved by vector search instead of by the
numbers, and was clearly worse (−24.4 a game, −44.6 to −4.3).

**Budget:** $17.96 of API credit on 2026-10-20, before D (~$2–3) and L (~$5); A2 and
C1 cost nothing. Every API run gets a cost estimate and approval first.

### The long learning curve (L)

D gives each memory copy 8 games, too few for a curve at 30 × 60 s, where one game
swings by hundreds of points. L asks the learning question directly: does
haiku-memory-4 get better the more games it has played?

- **One arm:** `haiku-memory-4`, advised by code-planner-fish, against
  code-planner-fish (the best code-only agent). Each copy plays its 16 games one
  after another on one memory, so game k has learned from games 1 to k−1.
- **Size:** 8 copies × 16 games (8 seeds × both seats a copy), 128 games, all 8
  copies at once. Each starts with empty memory in its own folder
  (`UTOPIA_MEMORY_COPY=long-N`, `agent_memory/haiku-memory-4-copylong-N`). Copy N's
  seeds start at 900 + 100·(N−1), stepping by 5, so no seed sits at the same game
  number in two copies.
- **Why 8 copies:** a 30 × 60 margin swings by about ±200 a game, and in D one copy
  rose by 400 points from its seeds alone. One copy's curve can't be told from luck;
  if most copies climb, that is learning. Pooled, a climb of about 100 points over
  the 16 games should show.
- **No paired baseline:** at 30 × 60 pairing with the no-memory arm didn't reduce
  the spread (gains varied more than margins), so the measure is the margin against
  code-planner-fish by game number: a trend line, blocks of 4 games, per copy and
  pooled.
- **What grows:** haiku-memory-2's part of the memory (facts, rules, past rounds).
  The decision-impact lessons stay fixed (scope `decision-impact-v1`).
- **Then, Sonnet:** the final memories, frozen (each game on a copy), on fresh
  seeds: Haiku against Sonnet with the same memory, paired by seed and seat. Price
  checked before launch.

### How each step tests memory

- **Pairs, not ladders.** For each model: the model alone (`haiku-fa`) against the same
  model with memory (`haiku-memory-2-fa`), both against code-planner-fish, on the same
  seeds and seats, compared game by game (`tools/memory_curve.py`).
- **Both arms get the same advice.** Both are advised by code-planner-fish, so a gain
  can only come from the model and its memory.
- **More than one model.** Haiku 5.5 (B), a local model (C1) and Sonnet 5.5 (C2): any
  strategist runs on a local model as `<agent>@ollama:<model>`. "Independent of model"
  means the paired gain holds on each of them.
- **No model at all.** code-planner-fish-memory (A2) asks the same question of code.
- **Learning curves.** Memory runs as 4 separate copies, each with its own folder, so
  they run side by side and each gives a curve: a copy's second half of games against
  its first. Memory should improve over games; no memory shouldn't.
- **The memory design to carry across models** is haiku-memory-2's: facts measured by
  code, rules that cite them, and the nearest past rounds by the numbers, now with
  school and census facts. A rule tagged `[untested]` caused the 30-round blowouts, so
  no rule should steer play until a fact supports it.
- **Both game lengths.** 10 × 30 s for numbers of games; 30 × 60 s (D) because that is
  where the plain LLM fails.
- **Sample size.** At 10 × 30 s the paired margin's sd is about 45 a game, so ~60
  games an arm resolve a 12-point gain. If B shows a larger effect, later steps need
  fewer games.

### 11.1 Phase A progress (2026-10-19)

Done, with tests (173 pass), no API spend:

- **Fishing advisor.** `haiku-fa` and `haiku-memory-2-fa` are plain haiku and
  haiku-memory-2 advised by code-planner-fish, with a rules prompt that no longer
  calls fishing their edge over the advisor. haiku-memory-2-fa keeps its own memory
  (`agent_memory/haiku-memory-2-fa/`, or `UTOPIA_HAIKU_MEMORY2_FA_DIR`, which is also
  how parallel copies of the memory arm get separate folders). The original agents are
  unchanged, so earlier results stay reproducible.
- **Population facts.** haiku-memory-2 now records schools each round and computes
  `schools.two_thirds` and `census.two_thirds`: games split at the median count two
  thirds of the way through. On the 30 × 60 games already played: census under
  1,663 won 3 of 5 (+97.8 a game); 1,663 or more won 1 of 5 (−329.2). (Schools weren't
  recorded then, so that fact starts with new games.)
- **Model-free memory arm.** `code-planner-fish-memory` (`agents/planner_memory.py`)
  measures its own fishing gold, seconds out and boat losses each game
  (`agent_memory/code-planner-fish-memory/`), and plans the next game with them,
  blended with the constants as a 5-round prior and less the expected cost of a sunk
  boat. One check game, seed 500: 568–531 against code-planner, recording 0–9 gold a
  round fished. `series --parallel` is refused for every agent with "memory" in its name.
- **Local model timing** (`tools/local_model_latency.py`, one round-1 decision, three
  tries): qwen3.6:35b-a3b **37–45 s** a decision, qwen3:4b **81–89 s** (it thinks
  longer). In lockstep that is about 7 and 14 minutes for a 10 × 30 game: 60 games is
  7–14 hours per model, so local runs are overnight runs. Both answered valid plans.

- **Local models** (`agents/ollama.py`): any LLM strategist runs on an Ollama model
  by spec, `<agent>@ollama:<model>`, e.g. `haiku-memory-2-fa@ollama:qwen3.6:35b-a3b`.
  The Ollama client takes the Anthropic client's arguments and returns its response
  shape, so the memory agents work on any model unchanged; a memory agent on a local
  model gets its own folder (`agent_memory/<agent>@<model>`). This does most of what
  "memory as a separate layer" was for: the same memory code, any model.
- **Analysis** (`tools/memory_curve.py`): memory series against a no-memory control,
  game by game on the same seeds and seats, with the learning curve (first half of
  each copy's games against its second half).
- **First model-free run started** (4 copies of code-planner-fish-memory, 16 games
  each, seeds 600–755, against code-planner-fish; control: code-planner-fish against
  itself on the same seeds and seats).

- **Anchor fix.** In the first local-model check game (3 rounds, qwen3.6:35b-a3b
  against code-planner-fish: 160–159, every plan valid, 80–200 s a decision with five
  series running alongside), code-planner-fish's boat sat where 0 wouldn't let go, and
  `Anchor` failed 8 times, so it bought nothing that round. `Anchor` now nudges the
  boat up into open water and tries again (up to 3 more times); a boat that anchors
  first time is unaffected. (The model-free runs above started before this fix.)

- **First model-free result: no gain, because there was nothing to learn.** 4 copies
  × 16 games of code-planner-fish-memory against code-planner-fish (seeds 600–755,
  10 × 30 s), each game paired with the no-memory control on the same seed and seat:
  **−7.9 a game (−19.1 to +3.3), ahead in 30 of 64**; first halves −5.5, second halves
  −10.3. What it learned is what code-planner-fish already assumes: 0.20–0.22 gold a
  second out (constant 0.21), 22–23 seconds out a round (constant 22), boats lost in
  2–5% of rounds fished. The constants came from haiku-memory-2's measured facts, so
  the control already carries that memory; the only change is the expected cost of a
  sunk boat, which makes fishing look slightly worse. The test of memory here has to
  start from not knowing: §11, step A2.

- **Memory switches** (S0): haiku-memory-2's four kinds of memory, each on or off by
  spec (`haiku-memory-2-fa[facts,rules]`), combined with any model
  (`...@ollama:qwen3.6:35b-a3b`); off means recorded but never shown, and no rules
  means no reflection call. Each spec has its own folder, `UTOPIA_MEMORY_COPY=N` makes
  copies (`agents/specs.py`). Ollama now answers 4 requests at once
  (`OLLAMA_NUM_PARALLEL=4`, through launchctl, until the Mac restarts).

- **Decision-impact memory, step 1: extracted** (`src/agentic_utopia/impact.py`,
  `tools/impact_report.py`, report in `agent_memory/decision-impact/report.md`). From
  every logged game, every player: 292 games (identical code-vs-code repeats dropped),
  7,240 island-rounds (planner 5,090, LLM 2,040, other 110), 1,892 windows. For each
  island-round: the situation (tagged as the Agent Engine type is), what it bought,
  fishing and its gold, then **what followed** (score gap next round, over 5 rounds, to
  the end) and **what each purchase was worth** in the simulator (the round with and
  without it, the planner playing the rest in both; replaying the logged purchases
  gets round scores exact 53% of the time and within 5 points 84%). Runs of decisions
  over 10-round windows (5 in 10-round games). Takes about 7 minutes on 16 cores.
  What it shows:
  - **10-round games:** a house is worth +15 to +18 points by the end; an early boat
    +29 (planner) to +37 (LLM). One *more* school or factory than it bought costs 23 to
    57 points by the end, while looking +1 to +3 the next round: nearly every one of
    those flips sign.
  - **30-round games:** single purchases are worth a few points (+4 to +15), as the
    horizon check predicted, except boats (+38 planner, +63 LLM, early). Where the LLMs
    saved in the middle game, one more factory, school or boat would have been worth
    +7, +5 and +13.
  - **Runs (measured, 30-round, small samples):** 3+ schools in the first 10 rounds
    +46 to the end against +4 for 1-2; buying 2+ boats in a window −93 (early) and −117
    (middle) to the end.
  - **Limits:** only 36 thirty-round games; the planner playing the rest makes the
    planner's choices look right; measured outcomes include how well the game was
    already going.
- **Decision-impact memory, lessons loaded.** `impact_memory.py` turns the records
  into 121 lessons (105 for single decisions by situation, 16 for runs), each a short
  text with its numbers and case counts, in `agent_memory/decision-impact/lessons.jsonl`
  and in Agent Engine (scope `decision-impact-v1`, `tools/impact_to_agent_engine.py`).
  Checked: a mid-game, census 1,450, behind-on-schools question gets that situation's
  school, house, factory and crop lessons, then the run lessons for mid-game. Local
  retrieval isn't scoped by user (an empty scope saw every record), so the store keeps
  only its own scope's records, and two test records were deleted from the local
  MongoDB.
- **The `impact` switch and haiku-memory-4.** `impact` is a fifth memory switch for
  the haiku-memory-2 agents: each round, the lessons for its situation (game length,
  phase, census band, schools against the opponent): up to 4 about single purchases,
  one per purchase, and 2 about runs. If there are none for exactly that situation it
  takes the nearest that has some (dropping the census band before the schools
  comparison) and says so. **haiku-memory-4** is haiku-memory-2's full memory plus
  `impact`, advised by code-planner-fish, reading from Agent Engine (or the lessons
  file with `UTOPIA_IMPACT_BACKEND=file`). Checked with a stand-in model on three
  situations: both sources return that situation's lessons. Not yet played.
- **Decision-impact memory, step 3: Agent Engine works.** The local stack now declares
  a custom type `decision_impact` with the same tags, stores and embeds records, and
  retrieves with exact tag filters (agentengine-memory/README.md, with the one
  workaround: `user_id` in the request body).

- **First memory-type test on Haiku (2026-10-20): no measurable effect, because the
  advice decides almost everything.** Four arms, each 4 copies × 16 games (seeds
  600–755, both seats, 10 × 30 s, lockstep) against code-planner-fish, all advised by
  code-planner-fish, compared game by game with the no-memory arm on the same seed
  and seat (`tools/memory_arms.py`). $1.26, no fallbacks, no failed retrievals.

  | Arm | Spec | Margin vs code-planner-fish | Gain over no memory | Departs from the advice |
  |---|---|---|---|---|
  | no memory | `haiku-memory-2-fa[]` | −2.7 (−13.3 to +8.0) | — | 11% of rounds |
  | haiku-memory-2's memory | `haiku-memory-2-fa` | −2.5 | +0.1 (−7.6 to +7.9) | 15% |
  | impact only | `haiku-memory-2-fa[impact]` | −0.7 | +2.0 (−5.1 to +9.1) | 10% |
  | both | `haiku-memory-4` | −0.5 | +2.2 (−5.5 to +9.8) | 13% |

  With a strong advisor, Haiku follows it in 85–90% of rounds and fishes in 93–95%, so
  each arm plays code-planner-fish's game with small changes: 9 to 16 of each arm's 64
  games ended with exactly the no-memory game's margin. No arm beats the advisor, and
  no memory beats no memory, by more than about 8 points a game. Learning curves are
  flat. This is a ceiling on the test, not evidence that memory can't help: memory
  can only change the few decisions the model makes for itself.

- **The same four arms at 30 × 60 s (step D, 2026-10-20).** 4 copies × 8
  games an arm, seeds 800–875. The first launch, 16 games at once, panicked the
  machine (watchdog timeout, memory compressor full): in lockstep, bridge.lua's wait
  loop spins about a million times a second without yielding, its garbage outran
  Lua's collector, and the waiting MAMEs grew to 508 GB between them. Fixed by
  collecting during the wait (a waiting MAME now stays at 283 MB); the replayed
  code-planner vs greedy game was the same game. A second fix keeps time asleep out of
  the 30-minute lockstep wait timeout, so a laptop sleep no longer ends the games
  waiting in it. Relaunched from empty memory, 8 games at once (the interrupted runs
  are in `runs/_interrupted-20261020/`). Games take 6–12 minutes and about $0.016.

  **Result: memory looks about +30 a game better than no memory, but nothing is
  clear of the noise.** 128 games, $2.36 ($0.018 a game), no errors; it ran through a
  multi-hour laptop sleep without losing a game. Compared game by game with the
  no-memory arm on the same seed and seat (`tools/memory_arms.py
  "20261020-[01][2-9]" "haiku-memory-2-fa[]"`):

  | Arm | Spec | Margin vs code-planner-fish | Gain over no memory | Ahead | First half → second half |
  |---|---|---|---|---|---|
  | no memory | `haiku-memory-2-fa[]` | −2.1 (−73.5 to +69.4) | — | — | — |
  | haiku-memory-2's memory | `haiku-memory-2-fa` | +30.8 | +32.9 (−58.1 to +123.9) | 17/32 | +32.0 → +33.8 |
  | impact only | `haiku-memory-2-fa[impact]` | −23.1 | −21.1 (−114.1 to +72.0) | 11/32 | −44.1 → +2.0 |
  | both | `haiku-memory-4` | +28.2 | +30.3 (−55.9 to +116.5) | 18/32 | +10.8 → +49.9 |

  Long games give memory more room than the 10 × 30 test (the gains are ten times
  larger), but a 30 × 60 game swings by ±100 or more, so 32 games an arm can't
  separate +30 from zero. The impact lessons alone did worse than no memory; added to
  haiku-memory-2's memory they added nothing. haiku-memory-4's rise from the first
  half to the second is one copy's (copy 4, seeds 860–895: −180.5 over its first 4
  games, +215.2 over its last 4); its other three copies were flat or fell. The same
  copy's seeds rose in the other two memory arms too (−62.0 → +128.8 and −114.2 →
  +121.0), so the rise belongs to those seeds, not to learning. D doesn't show
  learning across games; step L, with 32 games a copy, is the test of that.

- **The long learning curve (step L, 2026-10-20): haiku-memory-4 doesn't get better
  over 16 games.** 8 copies × 16 games in a row against code-planner-fish at 30 × 60,
  each copy on its own memory; $3.10. Two games crashed in round 28 on a planner bug
  (`buy(s, [])` returned None on an island overfilled by expected crops and rebels;
  fixed in `5e64b26`, after these series had loaded the old code) and are left out:
  126 games, numbered by the order played.

  | Games | Margin vs code-planner-fish | 95% interval |
  |---|---|---|
  | 1–4 | +1.4 | ±64.3 |
  | 5–8 | +59.0 | ±60.6 |
  | 9–12 | +39.9 | ±74.3 |
  | 13–16 | +38.5 | ±118.8 |

  Overall +34.6 a game (−6.6 to +75.8), 68 of 126 won, scores 2,320 to 2,285. The
  trend is flat: −0.19 a game, −3 ± 134 from game 1 to 16. 4 of 8 copies did better in
  games 9–16 than 1–8. The low first block is games 2 and 4 (game 1, empty memory, was
  +106), and odd games (the left seat) beat even ones throughout. Raw scores tell the
  same story, and code-planner-fish's rise and fall with them, so the seeds set the
  level; the margin is the better measure.

  What it bought barely changed after game 4: schools at rounds 10/20/30, houses,
  factories, boats, crops, fishing (85–86% of rounds) and departures from the advice
  (41% → 38% of rounds) all within noise. Two shifts short of significance: census
  lower (−59 at round 20, −86 at round 30), in line with the "watch census growth" rule
  its reflection wrote by game 4; and more rebels sent (4.9 → 7.1 a game), against its
  own rule. Its rules were rewritten after every game, but advised by
  code-planner-fish it keeps playing the advisor's build: memory changed what it
  knows more than what it does.

- **Memory on another model (step B2, 2026-10-20): Sonnet 5.5 did worse than Haiku 5.5,
  and memory helped neither clearly.** claude-memory-2 (haiku-memory-2 on any Claude
  model) with and without memory, on Haiku and Sonnet, advised by code-planner, 4
  copies × 16 games an arm at 10 × 30 s against code-planner-fish, all paired by seed
  and seat (`tools/memory_arms.py "20261020-1[89]" <baseline>`). $3.21 (Sonnet $0.03 a
  game without memory, $0.06 with; Haiku $0.005), no fallbacks, no errors.

  | Arm | Margin vs code-planner-fish | Rounds fished | Boats | Departs from the advice |
  |---|---|---|---|---|
  | Haiku, no memory | +3.9 (−9.3 to +17.1) | 81% | 1.8 | 35% |
  | Haiku, memory | −1.6 | 81% | 1.6 | 40% |
  | Sonnet, no memory | −16.6 (−30.3 to −2.9) | 34% | 1.0 | 52% |
  | Sonnet, memory | −12.3 | 52% | 1.0 | 39% |

  Paired: memory on Haiku −5.5 (−17.3 to +6.2); memory on Sonnet +4.3 (−9.5 to +18.1);
  Haiku over Sonnet +20.5 without memory (+3.7 to +37.3, the one clear result) and
  +10.7 with it (−6.0 to +27.5). No learning curve in any arm (blocks of 8 games).
  Sonnet's deficit is fishing, the edge that decides these games: without memory it
  fished a third of the rounds, Haiku four in five. Memory's facts (fishing gold a
  round) moved Sonnet to half the rounds and closed about a fifth of the gap, the one
  place memory visibly changed a decision.

Not done: the strategist classes are still named after Haiku (the model is now a
client, so this is naming, not function); a Sonnet run needs only the model name.

## 12. Current plan (2026-10-20): learning to beat code-planner-fish

This is the plan the project is following now. §12.1 logs the work done under it.

### The goal

In a strategic game like Utopia, can a model, memory, or both beat a good heuristic
agent? The heuristic is **code-planner-fish**, which stays deterministic. Success has
two parts, and both are needed:

1. **A learning curve that comes from memory.** This matters most: the agent plays
   better the more games it has remembered.
2. **The curve ends clearly above code-planner-fish.** A curve that never beats it is
   the Pac-Man result again.

Rebels and PT boats are fair game. The eventual opponent is the user, who is not
deterministic, so what memory learns has to be about the game and about opponents in
general, in terms of what anyone can see on the screen.

### Why §11's agents couldn't get there

- **They were anchored to the advice.** Each round the model got the planner's
  suggestion and chose whether to depart. It followed (no gain) or departed and lost
  points: Haiku followed code-planner-fish in 85–90% of rounds at 10 × 30 s, and
  Sonnet, making more of its own choices, did worse than Haiku (−20.5, step B2).
- **They asked the model to do the planner's job.** Weighing 30 rounds of
  consequences is arithmetic, and the simulator does it better.
- **Their memory looked backward.** Facts, rules and past rounds record what
  happened; the impact lessons were averages simulated by the planner itself, so they
  mostly said the planner was right. Rules were rewritten after every game, but what
  the agent bought didn't change (step L).
- **Nothing used the levers the planner ignores.** code-planner-fish never looks at
  the opponent, never uses rebels or PT boats, plans on an average catch and ignores
  pirates, and re-plans one round at a time with no long-term strategy.
- **The curve was measured on the training games,** each on a different seed, so a
  ±200 swing per game at 30 × 60 s buried any trend.

### The agent: the model proposes, the simulator tests, memory corrects

| Layer | Done by | What it does |
|---|---|---|
| **Strategist** | the model, at rounds 1, 10 and 20 | Proposes 3–5 whole-game strategies as concrete targets: schools by round 10, a census ceiling, boat policy, when to save, when to use a PT boat or rebels |
| **Look-ahead** | code | Simulates each strategy to the end of the game with the simulator as corrected by memory, including the opponent's likely response; returns predicted totals and risks |
| **Choice** | the model, with those numbers | Picks a strategy or revises one, weighing what the simulator can't: pirates, the opponent's boat, timing |
| **Executor** | code | Carries out the chosen targets each round, as code-planner-fish carries out its plan |
| **Memory** | code, after each game | The two kinds below |

What memory keeps, all of it pointed at the next decision:

| Memory | What it learns | Example | How it changes play |
|---|---|---|---|
| **Calibration** | where the simulator's predictions were wrong | fishing gold by round, actual against predicted; how often pirates sink a boat; real crop survival; when rebellions happen | every look-ahead gets more accurate |
| **Strategy ledger** | which strategy, chosen from which situation, led to what final margin | "schools first from a census over 1,200 at round 10: +40 over 6 games" | which strategy gets chosen; tried strategies are weighed against untried ones, so it explores early and settles on winners |
| **Opponents in general** | patterns keyed on what can be seen | "an opponent whose boat sits in the harbour is open to a PT boat"; "an opponent ahead on schools wins late" | which strategies are proposed and how the look-ahead models the opponent |

**A code-only version, alongside:** the same look-ahead and memory, with code choosing
strategies from the ledger instead of the model. The question is "a model, memory, or
both", and this arm separates what memory adds from what the model adds.

### Measuring the curve: frozen checkpoints on fixed seeds

- **Train** each copy on a stream of games against code-planner-fish, as in step L.
- **Checkpoint** its memory at games 0, 8, 16, 32 and 64.
- **Evaluate** each checkpoint, frozen, on **the same evaluation seeds** (for example 16
  seeds × both seats, kept apart from the training seeds).

Every checkpoint plays the same games, so the seeds cancel and the curve shows memory
alone; each checkpoint also says whether it beats code-planner-fish yet. Evaluation at
30 × 60 s, where strategy matters; the cost of the evaluation games is the main cost of
the curve.

### The steps

| Step | What | API cost | Status |
|---|---|---|---|
| **H** | **Headroom:** where code-planner-fish loses points at 30 × 60 s, from the games already logged: pirates and boats lost, rounds it saved, rounds under 100, census against schools, its forecast against the result | none | **done** (§12.1) |
| **P** | **Lever probes:** hard-coded strategies against code-planner-fish, no model: a PT-boat raid on its harbour, timed rebels, schools first, two-boat insurance, others H points to. Does any strategy beat it, and by how much? If none does, there is nothing to learn toward | none | **done** (§12.1): only late rebels, +45 |
| **S** | **Build:** strategist, look-ahead with calibration, executor, strategy ledger, opponent patterns; the code-only version beside it; PT boats and rebels in the motor commands and the simulator where missing | none to build; a few games to check | **done** (§12.1) |
| **C** | **The curve:** model and code-only versions, several copies each, checkpoints at 0–64 games evaluated on fixed seeds at 30 × 60 s against code-planner-fish | about $1 with Haiku (S's games: $0.0006–0.0009 a game); mostly time, ~25–30 h | **done** (§12.1): learns, +31 → +258 (code) and +144 → +412 (Haiku); against the wary opponent −1 and +82 |
| **G** | **Generalisation:** train on a mix of opponents (code-planner-fish, code-planner-fish-wary, greedy), 2 copies per chooser, 48 games; evaluate frozen checkpoints against the wary opponent and two it never trained on (code-planner, code-planner-fish-noisy); then against the user in the live window | under $1 with Haiku; 26 h | **done** (§12.1): doesn't carry over to the wary opponent; the code chooser improves against the noisy one (+130 over its empty memory) |
| **O** | **Opponent ledger:** claude-strategy-memory-opp (ledger in Agent Engine, split by the opponent's name and visible traits) against claude-strategy-memory, both with the corrected rebels price, on G's training and evaluation | $0.57; 16.5 h | **done** (§12.1): keeps the raid where it pays in training (+386 a game over the pooled ledger against code-planner-fish); at evaluation +32 to +59 over the pooled ledger, not clear of zero |
| **M** | **Memory bake-off:** the same Haiku strategist with five memories: none, the pooled ledger, the split ledger, the ledger plus rules it rewrites after every game (claude-strategy-memory-rules), and recall of the most similar past decisions by vector search in Agent Engine, with no ledger (claude-strategy-memory-recall). Trains the two new ones as G; evaluates every arm's empty memory and 48-game checkpoint on a second set of 8 seeds (4040-4075) as well, so each comparison has 16 seeds | $2.04 (both runs); 37 h (`tools/bakeoff.py`) | **done** (§12.1): **recall is the best memory.** Against the two opponents it never met it beats every other memory, each interval clear of zero (+80 to +107 a game); against the one it trained on, no memory beats an empty one |

H and P cost nothing and decide whether the rest is worth building: if a hard-coded
strategy already beats code-planner-fish by a wide margin, there is room for a learner
to find it and others; if nothing does, the target needs rethinking first.

Budget: about $9.50 of Anthropic credit left after step B2.

### 12.1 Progress

- **Step H, headroom (2026-10-20): code-planner-fish leaves 695 points a game on the
  table, most of them in the first 10 rounds, and ends with 437 gold it never uses.**
  Every logged 30 × 60 s game of code-planner-fish against another agent, 264 games
  (haiku-memory-4 158, haiku-memory-2-fa 96, code-planner 10); its opponents were mostly
  LLMs advised by code-planner-fish itself, so it won 124 and lost 140.
  `tools/headroom.py` reports it.

  | Where | What it shows | Points or gold |
  |---|---|---|
  | **Rounds 1–10** | round scores average 52; no house until round 3, about one by round 10; the planner buys factories, crops and a boat first | ~480 of the 695 points lost |
  | **Rounds 11–20** | scores rise from 75 to 93 as houses and schools come in | ~165 points |
  | **Rounds 21–30** | scores 93–95, close to the cap of 100 a round | ~53 points |
  | **Its forecast** | at round 1 it predicts a final total 289 points above what it gets (12%); 115 at round 11, 43 at round 21; worse in the games it lost (368 against 199) | an optimistic simulator steers every plan |
  | **Gold** | unspent gold climbs from about 50 to 437 by round 30, with 9 squares still free; its own score is near the cap, so the gold has nothing left to buy for itself | 321 a round over rounds 21–30: about 10 rebels or 8 PT boats, never spent on the opponent |
  | **Pirates** | 6.1 boats launched and 2.8 lost to pirates a game | ~150 gold a game on boats |

  What separates its wins from its losses (correlation with the margin): rounds at
  100 (+0.65), schools at round 20 (9.0 against 6.9, +0.58), its forecast error (+0.65
  to +0.69 in absolute terms: losses are games that went worse than planned), census at
  round 30 (1,359 against 1,461, −0.36) and rebels on its own island (−0.42). Boats lost
  matter less than expected (−0.23).

  So the room is in four places. **The opening**: whether a house earlier beats the
  planner's factory-first start, a trade-off it judges with an optimistic simulator.
  **Calibration**: the 12% optimism is exactly what calibration memory is for.
  **Idle gold late**: hundreds of gold a game that could go on rebels and PT boats
  against the opponent, a lever nothing has used. **Population**: more schools by round
  20 and a lower census in the games it won. The food and GDP split per round is
  approximate (a boat out fishing isn't counted in the holdings), so the per-part
  shortfalls aren't reported.

- **Step P, lever probes (2026-10-21): of four hard-coded levers only one beats
  code-planner-fish, rebels with its idle gold late in the game, by +45 a game; the
  other three lose.** Each probe is code-planner-fish with one strategy changed
  (`agents/probes.py`), 10 seeds (4000–4045) × both seats at 30 × 60 s, no model.
  Margins are paired by seed (the two seats of a seed averaged), which removes the seat
  advantage; unpaired, every interval is two to five times wider.

  | Probe | What it changes | Margin a game | 95% interval | Seeds ahead | Rounds 1–10 / 11–20 / 21–30 |
  |---|---|---|---|---|---|
  | **probe-rebels** | from round 21, up to 3 rebels a round onto the opponent, keeping 60 gold | **+45.0** | **+22.4 to +67.7** | **8 of 10** | 0 / 0 / +45 |
  | probe-discount | look-ahead weights round k ahead by 0.97^k | −39.2 | −151.6 to +73.1 | 4 | −2 / −52 / +14 |
  | probe-schools | at least 3 schools by round 10 and 9 by round 20 | −106.0 | −211.3 to −0.7 | 3 | −22 / −56 / −27 |
  | probe-house-first | a house in round 1 and a second by round 4 | −180.7 | −244.8 to −116.6 | 0 | +17 / −130 / −68 |

  - **Rebels** plays exactly code-planner-fish's game until round 21 (the margin over
    rounds 1–20 is 0 in every game), so the whole +45 is the rebels: about 11 sent a
    game, ending with 138 gold unspent instead of about 440. That is roughly 4 points a
    rebel, from gold that bought nothing. It is the first lever that uses the
    opponent, and the first strategy of any kind, model or code, clearly ahead of
    code-planner-fish.
  - **House first** wins the opening by 17 and then loses 130 in the middle rounds:
    its census ends at 1,592 against 1,358. The planner's factory-first opening was
    right, and step H's 480 points lost in rounds 1–10 aren't there to be had by
    building houses sooner.
  - **Schools** hit their targets (9.5 at round 20) and held the census to 1,306, but
    the schools cost more than the lower census saved, and 547 gold went unspent. Step
    H's link between schools and winning was a correlation, not a lever.
  - **Discount** is noise around zero: it plays a little differently in the middle
    rounds but isn't better or worse. A fixed 0.97 isn't the calibration the
    planner's 12% optimism needs.
  - **probe-pt-raid** isn't in the table. In one check (seed 4900, left seat) it sank 10
    of the opponent's 12 boats and still lost 2,491 to 2,528, since the raid costs its
    own fishing; from the right seat it never launched, because its own fishing boat
    keeps the harbour occupied. It needs that fixed before a full series.
  - code-planner-fish's own score swings with its opponent (mean 2,214 to 2,394 on the
    same seeds): fish, pirates and clouds play out differently once the two islands
    differ, so the seat-paired, per-seed comparison is the one to trust, at about ±25
    to ±110 a game for 20 games.

  So there is something to learn toward, but not where step H pointed. The planner's
  own economy is close to the best these levers find; the edge is in what it never
  does, using its gold against the opponent. That sets what the strategy ledger
  should try first in step S: when to start rebels, how many and what to keep back,
  the PT raid once it works from both seats, and both of them against opponents that
  aren't code-planner-fish (step G), since the user won't leave gold idle.

- **PT raid, fixed, and the rebels sweep (2026-10-21): the PT raid beats
  code-planner-fish by +599 a game; rebels are worth about +50 however they are
  tuned.** Same 10 seeds × both seats at 30 × 60 s, seat-paired.
  - **Why the raid never launched from the right seat:** not the harbour. The planner
    spends nearly all its gold each round, so the raid rarely had 65 to hand, and by
    the time it did (round 16 on seed 4900) the opponent had stopped buying boats. The
    raid now plans with the PT boat's 40 gold set aside while the opponent has a
    fishing boat, and launches it after its purchases (`probes.PTRaid.plan`).

  | Probe | Margin a game | 95% interval | Seeds ahead | Rounds 1–10 / 11–20 / 21–30 |
  |---|---|---|---|---|
  | **probe-pt-raid** | **+598.9** | **+314.9 to +882.8** | 8 of 10 (17–3 in games) | +1 / +184 / +414 |
  | probe-rebels-r15x5 (from 15, 5 a round, keep 30) | +53.9 | +25.0 to +82.7 | 10 of 10 | 0 / +1 / +53 |
  | probe-rebels-x5 (from 21, 5 a round) | +53.9 | +26.5 to +81.2 | 8 | 0 / 0 / +54 |
  | probe-rebels (from 21, 3 a round, keep 60) | +45.0 | +22.4 to +67.7 | 8 | 0 / 0 / +45 |
  | probe-rebels-r15 (from 15) | +43.9 | +21.3 to +66.4 | 8 | 0 / +1 / +43 |

  - **The raid works by breaking code-planner-fish:** it rebuys a fishing boat every
    time one sinks (17.9 launched and 16.8 sunk a game, against 6.2 and 2.9 normally)
    and has no boat for about 26 of 30 rounds. Its census runs to 1,800–3,000 and it
    scores about 1,090. The raider pays for it too, about 1,690 against a normal 2,300,
    since it stops fishing. It lost 3 of 20 games.
  - **That is an exploit of a deterministic bot, not a strategy that would beat a
    person.** A player who sees a PT boat waiting would stop rebuying boats, fish
    away from it, or raid back. The plan's warning applies directly: memory that learns
    "raid" against code-planner-fish learns about code-planner-fish. Step G has to test
    it against an opponent that answers a raid (code-planner-fish that stops rebuying
    boats while a PT boat is near would be a cheap first one), and C's curve should be
    read with this in mind.
  - **Rebels are an on/off lever:** starting at round 15 sends no more (about 11 a game
    either way: the planner has no spare gold before round 21), and 5 a round adds
    about 9 points. A learner has little to tune here beyond turning them on.

- **Step S, built (2026-10-21): strategy-memory and claude-strategy-memory**
  (`agents/strategy.py`, AGENTS.md). code-planner-fish carries out a strategy chosen at
  rounds 1, 11 and 21 from a menu of step P's levers (4, 4 and 5 arms); a strategy
  ledger records each choice and its value (the margin from that point to the end);
  the code version chooses by Thompson sampling, the Claude version by asking Claude
  with the same ledger, calibration and opponent record in front of it. Both plan with
  their own measured fishing gold. `UTOPIA_MEMORY_FROZEN=1` freezes a checkpoint (and
  lets its evaluation games run in parallel).
  - **Smoke games** (30 × 60 s against code-planner-fish, one each): strategy-memory
    sampled schools, planner, rebels-3+pt-raid and won 2,483–2,339; claude-strategy-memory
    first chose planner at all three points ("the safe choice" with an empty memory:
    §11's anchoring again) and won 2,547–2,502. Told that planner everywhere is
    code-planner-fish's own play and worth about 0 against it, it explored: discount,
    pt-raid, pt-raid, and won 2,106–1,942. Claude cost $0.0006–0.0009 a game.
  - **For step C:** with Haiku the whole curve is about $1 (4 copies × 64 training
    games, plus 5 checkpoints × 4 copies × 32 evaluation games, about 900 games); with
    Sonnet about $16. Time is the real cost: about 6.6 minutes a game per slot with 8
    running, so roughly 7 hours of training (copies side by side) and 9 of evaluation
    per arm. Checkpoints are copies of a copy's folder (`strategy-memory-copy1` →
    `strategy-memory-copy1-ck8`), evaluated with `UTOPIA_MEMORY_COPY=1-ck8
    UTOPIA_MEMORY_FROZEN=1`.

- **code-planner-fish-wary, the first opponent that answers a raid (2026-10-21).**
  code-planner-fish that, while the opponent has a PT boat on the water, buys no
  fishing boats and runs from the PT boat while fishing; otherwise identical, and
  still deterministic. probe-pt-raid against it, same 20 games: **+36.4 a game**
  (−112 to +185), against +599 when code-planner-fish keeps rebuying. So the raid's
  edge is almost all the exploit.

- **Step C launched (2026-10-21, 13:4x), unattended:** `tools/curve.py run
  runs/curve-c-20261021`, under `caffeinate`. Both arms (strategy-memory, and
  claude-strategy-memory on Haiku 5.5), 4 copies each, each copy training on its own
  seeds (10000 + 1000 k) against code-planner-fish; checkpoints at 8, 16, 32 and 64
  games, each frozen and evaluated on seeds 4000–4035 × both seats against
  code-planner-fish while training goes on; checkpoint 0 (empty memory) once per arm;
  checkpoint 0 and the final checkpoints also against code-planner-fish-wary. Frozen
  Claude is told evaluation games aren't remembered, so it shouldn't explore. A dry
  run (2 training games, every kind of evaluation) went end to end first. The report
  is `runs/curve-c-20261021/report.txt`.

- **Step C done (2026-10-22, 19:59; about 30 hours, about $0.40 of Haiku).** Frozen
  checkpoints, 8 seeds × both seats each, 30 × 60 s, seat-paired margin with 95%
  interval, pooled over 4 copies (ck0 is one empty memory):

  | Against code-planner-fish | ck0 | ck8 | ck16 | ck32 | ck64 |
  |---|---|---|---|---|---|
  | strategy-memory (code) | +31 (−52 to +114) | +112 (+7 to +216) | +187 (+115 to +259) | +231 (+122 to +339) | **+258** (+143 to +372), 51/64 |
  | claude-strategy-memory (Haiku) | +144 (+2 to +286) | +331 (+194 to +467) | +289 (+180 to +398) | +307 (+161 to +453) | **+412** (+284 to +541), 53/64 |

  | Against code-planner-fish-wary | ck0 | ck64 |
  |---|---|---|
  | strategy-memory | +31 (−52 to +114) | −1 (−76 to +74), 34/64 |
  | claude-strategy-memory | +24 (−107 to +154) | +82 (−15 to +179), 38/64 |

  - **There is a learning curve, and it beats code-planner-fish:** both arms are clear
    of zero from 8 games on. The code arm climbs steadily; Haiku starts higher (with
    an empty memory it already tries rebels+PT raid at round 21) and its choices are
    fixed from ck8 on, so its rise from ck8 to ck64 is within noise.
  - **What was learned is the exploit.** At ck64 every copy of both arms raids at
    round 11 or 21 (7 of 8 at both), the arm step P found worth +599 against a
    code-planner-fish that rebuys sunk boats. The openings differ by copy (code:
    planner ×3, discount ×1; Haiku: discount ×2, schools ×2).
  - **Against an opponent that answers the raid it mostly doesn't carry over.** The
    code arm is back to 0; Haiku's +82 is the best result against the wary opponent so
    far but its interval includes zero, and it rests on two copies (discount opening,
    +128 each; the schools copies +11 and +59). The memory never saw a wary opponent,
    and the code chooser ignores the opponent by design.
  - **Next (G):** train against code-planner-fish-wary (and a mix of opponents), so
    the ledger values strategies that don't rely on the rebuy habit; the opponent
    record (does it rebuy, does it flee) should decide whether to raid.

- **Step G set up (2026-10-22).** `tools/step_g.py`, as step C's driver but each copy
  trains on code-planner-fish, code-planner-fish-wary and greedy in turn (one seed, both
  seats, each), so the ledger holds opponents that answer a raid and ones that don't,
  and anything learned has to work beyond the rebuy habit. 2 copies per chooser from an
  empty memory, 48 games each (seeds 21000 + 1000 k, 5 apart). Checkpoints at 12, 24
  and 48 games, frozen, on seeds 4000–4035 × both seats: all against the wary opponent;
  0 and 48 also against code-planner and **code-planner-fish-noisy** (new: the wary
  planner buying one of its 5 next-best sets in 30% of rounds), neither seen in
  training. The report also gives training margins by opponent, first half against
  second. Results are reported per opponent, since code-planner-fish in the mix keeps
  the raid paying there. Agent Engine as the ledger's store waits for G: once the
  ledger holds several opponents, a finished G ledger can be loaded into it and
  evaluated frozen against the file version on the same memory.

- **Step G done (2026-10-23, 13:39; 26 hours).** Seat-paired margin, 95% interval, 2
  copies per chooser pooled (empty memory: one); the change is checkpoint 48 against
  the empty memory, paired by seed:

  | Opponent | Chooser | ck0 | ck12 | ck24 | ck48 | ck48 − ck0 |
  |---|---|---|---|---|---|---|
  | code-planner-fish-wary (trained on) | code | +31 | +15 | −5 | −19 (−101 to +62) | −51 (−148 to +47) |
  | | Haiku | +6 | +52 | −57 | −106 (−215 to +3) | −112 (−317 to +93) |
  | code-planner (never trained on) | code | +107 | | | +192 (+111 to +273) | +85 (−55 to +226) |
  | | Haiku | +129 | | | +114 (+64 to +165) | −14 (−148 to +119) |
  | code-planner-fish-noisy (never trained on) | code | +73 | | | +203 (+94 to +312) | **+130 (+16 to +244)** |
  | | Haiku | +114 | | | +38 (−50 to +127) | −76 (−198 to +46) |

  Training margins, first 24 games against last 24: against code-planner-fish +149 →
  −4 (code), +212 → +58 (Haiku); against the wary one −85 → +25, −160 → −16; against
  greedy +301 → +485, +338 → +494.

  - **No curve against the opponent that answers the raid.** Both choosers end at or
    below their empty memory against code-planner-fish-wary. One code copy's 12-game
    checkpoint (schools, rebels, rebels-3: +135 on its own) looked like a strategy
    that beats it, but the next checkpoints moved away from it.
  - **The code chooser learned something that carries to an opponent it never saw:**
    +130 over its empty memory against code-planner-fish-noisy, clear of zero, and
    +85 against code-planner (not clear). At 48 games it plays planner at round 11
    and rebels late, with a discount or planner opening: no raid, the late-rebels lever
    step P found, which works on any opponent that doesn't answer rebels.
  - **The Haiku chooser didn't.** It kept raiding at round 11 in half its games, which
    costs against both wary opponents and pays against code-planner-fish and
    code-planner; it ends below its empty memory on all three.
  - **Why:** the ledger pools every opponent. The code chooser can only learn the arm
    best on average over the mix; Haiku sees opponent averages but no ledger per
    opponent, so the raid's big wins against code-planner-fish keep it on the menu.
    Training's falling margin against code-planner-fish (the raid being given up) and
    rising one against the wary opponent are that average moving.
  - **So memory helps when what it learns is the same for every opponent, and doesn't
    yet adapt to who it is playing.** The next step is a ledger conditioned on the
    opponent: what this opponent visibly does (fishes after a sinking, flees a PT boat,
    answers rebels), from earlier games against it and from this game so far, chosen
    per decision. That is the tagged retrieval Agent Engine's custom memory does, so
    that test now has something to choose between.

- **Opponent-conditioned ledger built (2026-10-27): claude-strategy-memory-opp.**
  claude-strategy-memory with its ledger in Agent Engine as a custom type,
  `strategy_ledger`, each decision tagged with what the opponent visibly did: its name
  (who sits across), whether it fishes (judged before my first PT boat, since a raid
  sinks its boat), and whether it answers a raid (bought a fishing boat while my PT boat
  was out, seen as its gold falling by exactly 25, or not in 3 rounds of it). At each
  decision point the profile is this game's so far, else earlier games against the same
  opponent; retrieval by exact tags goes from this opponent and its traits down to every
  opponent, and Claude weighs the first level with 6 or more decisions, beside the
  every-opponent ledger. Agent Engine is the store and the filter only: the agent takes
  every matching record, so the file backend (`UTOPIA_LEDGER_BACKEND=file`) chooses the
  same ones. Smoke games (one seed, both seats, against code-planner-fish-wary, empty
  memory): both lost (−397 a game, exploring with nothing in memory), every decision was
  saved and the second game read the first's back by tag. It found one bug: the wary
  opponent was recorded as not fishing because my raid had sunk its boat, fixed by
  judging fishing before the raid. Cost $0.002 for the two games. To find out whether
  it helps: train it on step G's mix and compare it with G's claude-strategy-memory on
  G's evaluation seeds.


- **Rebels price fixed (2026-10-27).** The strategist prompt said rebels cost 15 gold;
  they cost 30 (the executor always paid 30). Every Claude chooser before this point,
  step C's and G's included, was told the wrong price, so the comparison below retrains
  plain claude-strategy-memory with the right one rather than reusing G's.

- **Opponent ledger against the pooled one (2026-10-28, 10:52; 16.5 hours).** Step G's
  driver (`G_ARMS=claude-strategy-memory,claude-strategy-memory-opp G_PREFIX=h`), both
  arms Haiku 5.5 from an empty memory, 2 copies each, the same training seeds and
  opponents, the same evaluation seeds. Seat-paired margin, 95% interval; differences
  paired by seed:

  | Opponent | pooled ck0 | pooled ck48 | opponent ck0 | opponent ck48 | opponent − pooled at ck48 |
  |---|---|---|---|---|---|
  | code-planner-fish-wary (trained on) | +76 | −20 (−106 to +65) | +41 | +39 (−63 to +140) | +59 (−94 to +212), ahead on 5 of 8 seeds |
  | code-planner (never trained on) | +113 | +48 (−25 to +121) | +136 | +81 (−7 to +169) | +33 (−33 to +100), 5 of 8 |
  | code-planner-fish-noisy (never trained on) | +136 | +93 (−39 to +226) | +160 | +125 (−15 to +265) | +32 (−153 to +217), 4 of 8 |

  ck48 − ck0: pooled −96, −65, −43; opponent ledger −3, −55, −35 (no interval clear of
  zero). In training, game by game on the same seed and seat (opponent − pooled):
  against code-planner-fish +231 in the first 24 games and **+386 (+184 to +588)** in
  the last 24; against the wary opponent +36 and +32; against greedy −157 and −82.

  - **The split ledger does what it was built for in training.** Against
    code-planner-fish, which doesn't answer a raid, it kept the raid (+262 a game in the
    second half), where the pooled ledger learned "don't raid" from the wary games and
    fell to −123. Against the wary opponent it moved from the raid to rebels at round 11.
  - **At evaluation it is a little ahead of the pooled ledger on all three opponents,
    and clear of zero on none.** Neither arm shows a curve: both end at or below their
    empty memory, whose look-ahead advice already plays well. With the right rebels price
    the pooled Haiku chooser no longer collapses against the wary opponent (−20 at 48
    games, against G's −106).
  - **Ledger levels at 48 games:** against the wary opponent every decision used "this
    opponent" (6 decisions each, the games in which it had raided and seen the answer).
    Against the two it never saw, round 1 had only "every opponent" (nothing is visible
    yet), and rounds 11 and 21 used "opponents like this one".
  - **What costs it against the noisy opponent:** at round 11 it knows the opponent
    fishes but not whether it answers a raid, which it can only find out by raiding. The
    level for "fishes, answer unknown" holds code-planner-fish's raid wins (+268 over 22
    games), so it raided in all 32 games; by round 21 it had seen the answer and switched
    to rebels-5. A trait it can only learn by testing needs either a cheap test or a
    prior that an unknown opponent may answer.
  - **Cost:** $0.57 of Haiku for 192 training and 416 evaluation games' decisions.

- **Memory bake-off (started 2026-10-28, 15:00).** Back to the question of §11 and §12:
  does any memory structure make the same Haiku strategist play better? Five arms, one
  chooser (Haiku 5.5 at rounds 1, 11 and 21, code-planner-fish executing), only the memory
  different: none; the pooled ledger; the split ledger; **ledger + rules**, which after each
  game rewrites at most 250 words of rules citing the ledger (procedural memory on top of
  the numbers); and **recall**, which sees no ledger, only the 12 past decisions at that
  point whose situation text is most like this one, found by vector search in Agent Engine
  (episodic memory, the way Agent Engine is mostly used). The pooled and split arms reuse
  step O's training; the new two train on the same seeds and opponents. Every arm's empty
  memory and 48-game checkpoints are also evaluated on seeds 4040-4075, so each comparison
  rests on 16 seeds, not 8. Dry run (4 training games each): recall retrieved 0, 1, 2, 3
  past decisions as memory grew and its frozen checkpoint saw only its own; rules cited
  ledger numbers in every version. `tools/bakeoff.py report runs/bakeoff-20261028` shows
  what has finished. Atlas isn't needed: the local stack runs the same server images with
  vector search.

- **Memory bake-off results (2026-10-30, 04:16; 37 hours).** Frozen 48-game checkpoints,
  2 copies each, 16 seeds × both seats (4000-4035 and 4040-4075); "none" is the empty
  memory, run twice (64 games an opponent). Margin a game, 95% interval over seeds;
  differences paired by seed. 4 of 1,280 games crashed at the round-21 decision (the
  emulator's 30-minute wait ran out with 16 games on 18 cores); the two evaluation games
  among them were replayed with a longer wait, the two training games left out.

  | Memory | vs wary (trained on) | over none | vs code-planner (new) | over none | vs noisy (new) | over none |
  |---|---|---|---|---|---|---|
  | none | +60 | | +127 | | +132 | |
  | pooled ledger | +36 | −24 (−155 to +106) | +129 | +2 (−109 to +114) | +107 | −25 (−105 to +56) |
  | split ledger | +23 | −37 (−155 to +81) | +136 | +9 (−90 to +109) | +125 | −7 (−114 to +100) |
  | ledger + rules | +4 | −56 (−158 to +46) | +120 | −6 (−124 to +111) | +87 | −45 (−137 to +47) |
  | **recall** | −6 | −65 (−198 to +68) | **+247** | **+120 (+32 to +208)**, 11 of 16 | +174 | +42 (−50 to +134) |

  - **The second seed set undid the split ledger's lead.** On step O's 8 seeds it was +59
    over the pooled ledger against the wary opponent; on the new 8 it was behind, and over
    16 it is −13. Eight seeds were enough to make noise look like a 59-point effect.
  - **Against the opponent they trained on, no memory beats an empty one.** All four end
    within 65 points of it, below it, with intervals of ±100 or more. The empty memory's
    look-ahead advice already plays well; what 48 games add is noise about which arm
    won lately.
  - **Recall beats every other memory against the opponents it never met.** Both
    copies agree (+246, +247). In training it played by opponent: against greedy, which
    doesn't fish, it followed the planner at round 11 and sent rebels-3 at round 21 in
    all 16 games of each copy; against the fishing opponents it raided. Against
    code-planner the past decisions most like the situation are the greedy ones (the
    text says the opponent "rarely or never fishes"), so it played greedy's plan in 57
    of 64 games. The empty memory chose that plan in 30 of 64 and the costly rebels-5
    in 10. The ledgers average over every opponent, so they play one policy against all
    of them; rules saw the same evidence and wrote rules that mostly said raid.
  - **Against both unseen opponents together** (each seed's margin averaged over
    code-planner and the noisy opponent, recall minus the other memory, paired by seed):

    | Recall minus | vs code-planner | vs noisy | both unseen |
    |---|---|---|---|
    | none | +120 (+32 to +208) | +42 (−50 to +134) | **+81 (+26 to +137)**, ahead on 13 of 16 seeds |
    | pooled ledger | +118 (+26 to +210) | +67 (−47 to +180) | **+92 (+10 to +175)**, 13 of 16 |
    | split ledger | +111 (+21 to +200) | +49 (−55 to +153) | **+80 (+3 to +158)**, 12 of 16 |
    | ledger + rules | +127 (+4 to +249) | +87 (−31 to +205) | **+107 (+10 to +204)**, 13 of 16 |

    Recall has the best margin of the five against both unseen opponents, and beats every
    other memory against them with the interval clear of zero. **It is the superior memory
    type of the bake-off.**
  - **What is still open:** against the opponent it trained on it is no better than an
    empty memory (−65, −198 to +68), like every other memory; against its own empty
    memory (its prompt shows situations, not a ledger) the gain over the unseen opponents
    is +51 (−13 to +115), so part of its edge may be the layout of what it is shown
    rather than what 48 games taught it; and combining the two unseen opponents was
    chosen after seeing the results. A third seed set would settle both.
  - **Rules didn't help.** Its rules settled on round-1 discount and round-11 raids in
    one copy, rebels in the other, and below the empty memory everywhere (−6 to −56).
  - **Training curves:** none. Over the second half of training against
    code-planner-fish, rules fell from +276 to +21 a game and recall from +153 to +121.
  - **Cost:** $2.04 of Haiku over both runs (Agent Engine is local, Voyage embeddings
    pennies).
  - **So, for the question of this plan:** the superior memory is **recall**: episodic
    memory in Agent Engine, each decision saved with its situation and what it was worth,
    retrieved by vector search on the situation in words. Memory that summarises outcomes
    (the ledgers) or turns them into advice (rules) doesn't make Haiku play better here;
    recall does something they can't, carrying what it learned against one opponent to a
    new one that behaves the same way. It becomes the memory to build on: next, more
    opponents to learn from (so a new one finds a like one), and then the user in the
    live window.

- **Model league (2026-10-31, 08:17; 20½ hours).** Does the same memory play as well on
  another model? claude-strategy-memory-recall on four models, every seat reading a frozen
  copy of Haiku's 48-game recall memory (two copies, `h1-ck48` and `h2-ck48`): Claude Haiku
  5.5, qwen3.6:35b-a3b and Liquid's LFM2.5-24B-A2B (both local in Ollama; LFM's OpenRouter
  endpoint couldn't cap its reasoning and returned mostly empty answers) and TypeSafe's Jev
  1.13 (a decision model on OpenRouter that picks from the menu with probabilities and
  writes no text). Round robin, 30 × 60 s: 6 pairs × 8 seeds (4000-4035) × both seats × 2
  copies = 192 games. `tools/model_league.py report runs/league-20261030`; the dashboard is
  https://claude.ai/artifact/N7t1fYSkyZhbL8rVLNwKRA.

  | Row over column | Haiku 5.5 | qwen3.6 35B | LFM2.5 24B | Jev 1.13 |
  |---|---|---|---|---|
  | Haiku 5.5 | | −11 (−119 to +97) | −6 (−152 to +139) | **+133 (+3 to +263)** |
  | qwen3.6 35B | +11 | | **+119 (+6 to +232)** | +80 (−84 to +244) |
  | LFM2.5 24B | +6 | −119 | | +41 (−96 to +178) |
  | Jev 1.13 | −133 | −80 | −41 | |

  | Model | Margin a game (96 games) | Won | Median wait | Model's own time | Cost |
  |---|---|---|---|---|---|
  | qwen3.6 35B | **+70.0** | 52 | 279 s | 81 s | none (local) |
  | Haiku 5.5 | +38.6 | 52 | 3.5 s | 3.5 s | $0.15 |
  | LFM2.5 24B | −23.9 | 47 | 1,483 s | 152 s | none (local) |
  | Jev 1.13 | −84.7 | 41 | 0.3 s | 0.3 s | $0.03 |

  - **The memory carries to other models.** A local open-weights model reading Haiku's
    memory plays as well as Haiku (+11, −97 to +119) and tops the league on margin. Haiku
    and qwen also chose alike: the planner at round 1 (48 and 78 of 96), the PT raid at
    rounds 11 and 21.
  - **Two results are clear of zero:** Haiku over Jev (+133) and qwen over LFM (+119).
    Jev, which takes the briefing as a state record and returns a choice with no
    reasoning, finished last; it chose discount or house-first at round 1 in 95 of 96
    decisions, where the memory mostly says planner. LFM leaned the same way (house-first
    36, discount 29, planner 23).
  - **Seats:** the left seat won 105 of 192; its edge, half the swing between the two
    seats on the same pairing, seed and copy, is +49 (−28 to +126, 96 pairs). Not clear
    of zero; the left seat was favoured in §7.8 too.
  - **Memory copies:** copy 1 minus copy 2 for the first-named model is −120 (−279 to
    +40, 96 pairs). Not clear of zero either; two copies of one 48-game training can
    differ by that much in what they recall.
  - **Latency:** the wait is mostly queueing: the two local models shared one GPU with up
    to 4 games deciding at once. Ollama's own durations (`model_s` in each strategy note,
    recorded from the Jev pairings on) give 81 s for qwen and 152 s for LFM against waits
    of 279 s and 1,483 s. LFM reasons at length before it answers, and 3 of its 288
    decisions passed the hour's limit and fell back to the code chooser (games kept).
  - **So:** recall memory is not tied to the model that wrote it. A free local model
    plays it as well as Haiku, about 20 times slower per decision; the two that lost
    chose differently from what the memory mostly says (house-first and discount at
    round 1).
