# Decision-impact report

292 games, 7,240 island-rounds, 1,892 windows (every player; repeats of identical code-vs-code games dropped).

Island-rounds by source: llm 2,040, other 110, planner 5,090.

## How well the simulator replays the logged games

Replaying each island's logged purchases from round 1: mean round-score error 2.6 points, exact in 53% of rounds, within 5 in 84%. (Errors build up over a game: crop deaths are random, and the simulator doesn't see pirates or rebels.)

## What one purchase was worth (simulated)

From the round's real starting state, the round played with and without one purchase (one it made, or one more it could afford), the depth-1 planner choosing every later round in both. Points to the island; *flips* = the next round and the game's end point opposite ways. Because the planner plays the rest, the planner's own choices tend to look right: read the split table below for where the LLMs differed.

| Game | Phase | Purchase | n | Next round | 5 rounds | To the end | Flips |
|---|---|---|---|---|---|---|---|
| 10 | early | crops | 1,529 | +5.5 | +3.3 | +2.1 | 1% |
| 10 | early | factory | 380 | +3.0 | -25.0 | -34.9 | 99% |
| 10 | early | fishing_boat | 905 | +5.7 | -3.0 | -4.6 | 55% |
| 10 | early | housing | 514 | +17.0 | +18.2 | +17.7 | 1% |
| 10 | early | school | 627 | +1.1 | -27.5 | -55.6 | 100% |
| 10 | middle | crops | 1,457 | +3.8 | +2.5 | +2.4 | 3% |
| 10 | middle | factory | 435 | +2.9 | -22.2 | -23.5 | 97% |
| 10 | middle | fishing_boat | 184 | +4.2 | -15.7 | -14.7 | 65% |
| 10 | middle | housing | 397 | +14.8 | +14.8 | +14.8 | 0% |
| 10 | middle | school | 495 | +1.0 | -33.0 | -38.5 | 100% |
| 10 | late | crops | 1,912 | +2.3 | +2.0 | +2.0 | 0% |
| 10 | late | factory | 387 | +2.6 | -1.4 | -1.4 | 33% |
| 10 | late | fishing_boat | 363 | +4.3 | +3.5 | +3.5 | 23% |
| 10 | late | housing | 160 | +10.5 | +10.5 | +10.5 | 0% |
| 10 | late | school | 300 | +1.1 | -6.2 | -6.2 | 73% |
| 30 | early | crops | 648 | +3.4 | +3.3 | -0.7 | 8% |
| 30 | early | factory | 280 | +3.5 | +3.1 | +15.5 | 9% |
| 30 | early | fishing_boat | 136 | +9.0 | +18.0 | +36.3 | 23% |
| 30 | early | housing | 37 | +14.2 | +24.4 | -5.3 | 16% |
| 30 | early | school | 176 | +3.2 | +2.7 | +7.4 | 14% |
| 30 | middle | crops | 660 | +3.0 | +2.5 | +1.8 | 2% |
| 30 | middle | factory | 160 | +2.7 | +5.4 | +8.3 | 0% |
| 30 | middle | fishing_boat | 88 | +4.7 | +11.3 | +21.3 | 6% |
| 30 | middle | hospital | 18 | +0.1 | -0.1 | -0.1 | 0% |
| 30 | middle | housing | 212 | +8.5 | +9.0 | +7.0 | 3% |
| 30 | middle | school | 388 | +2.3 | +3.2 | +3.8 | 2% |
| 30 | late | crops | 684 | +3.5 | +3.5 | +3.4 | 1% |
| 30 | late | factory | 548 | +0.4 | +0.5 | +0.5 | 0% |
| 30 | late | fishing_boat | 253 | +1.4 | +1.3 | +1.3 | 2% |
| 30 | late | hospital | 480 | +0.1 | +0.1 | +0.0 | 1% |
| 30 | late | housing | 531 | +0.5 | +0.5 | +0.4 | 0% |
| 30 | late | school | 633 | +0.4 | +0.5 | +0.5 | 1% |

### Purchases made against one more, by whose games (simulated, to the end)

*Made*: what a purchase it made was worth (the round without it). *One more*: what adding one it could afford would have been worth. Cells with fewer than 10 cases are left out.

| Game | Phase | Purchase | Made: planner | Made: LLM | One more: planner | One more: LLM |
|---|---|---|---|---|---|---|
| 10 | early | housing | +17.7 (374) | +17.7 (138) |  |  |
| 10 | early | school |  |  | -56.6 (575) | -43.5 (49) |
| 10 | early | factory |  |  | -36.0 (350) | -23.1 (26) |
| 10 | early | fishing_boat | +28.7 (249) | +36.6 (153) | -34.1 (488) | -17.7 (13) |
| 10 | early | crops | +6.7 (725) | +2.3 (271) | -4.2 (390) | -4.8 (137) |
| 10 | middle | housing | +14.8 (306) | +14.5 (88) |  |  |
| 10 | middle | school |  |  | -40.0 (328) | -35.7 (166) |
| 10 | middle | factory |  |  | -25.0 (288) | -20.5 (139) |
| 10 | middle | fishing_boat | +23.4 (43) | +14.2 (32) | -41.2 (92) | -22.2 (17) |
| 10 | middle | crops | +7.1 (627) | +1.4 (206) | -1.7 (434) | -3.1 (186) |
| 10 | late | housing | +10.0 (105) | +11.3 (54) |  |  |
| 10 | late | school | +0.9 (26) | +0.6 (19) | -7.5 (184) | -7.6 (69) |
| 10 | late | factory | +2.2 (163) | +1.5 (71) | -7.0 (105) | -5.5 (46) |
| 10 | late | fishing_boat | +7.0 (184) | +5.4 (45) | -1.8 (113) | -2.1 (21) |
| 10 | late | crops | +4.0 (798) | +2.7 (315) | -0.2 (597) | -0.3 (196) |
| 30 | early | housing | +14.2 (13) | +5.3 (18) |  |  |
| 30 | early | school | +10.3 (117) | +7.9 (31) |  | +1.0 (15) |
| 30 | early | factory | +14.6 (171) | +15.9 (87) |  | +20.2 (14) |
| 30 | early | fishing_boat | +37.7 (43) | +62.6 (54) | -5.0 (32) |  |
| 30 | early | crops | +5.5 (251) | -5.8 (119) | -4.4 (169) | -3.2 (80) |
| 30 | middle | housing | +9.3 (128) | +4.9 (50) | -0.3 (24) |  |
| 30 | middle | school | +3.7 (240) | +4.7 (99) | +0.2 (24) | +4.6 (17) |
| 30 | middle | factory | +9.7 (53) | +8.8 (44) | +0.1 (34) | +7.2 (17) |
| 30 | middle | fishing_boat | +35.3 (11) | +39.7 (33) | -0.1 (30) | +13.1 (14) |
| 30 | middle | crops | +4.8 (260) | +1.8 (131) | -1.0 (169) | -1.5 (74) |
| 30 | late | housing | +4.9 (27) | +4.7 (21) | -0.1 (382) | -0.0 (92) |
| 30 | late | school | +1.1 (90) | +0.9 (91) | +0.1 (349) | +0.6 (83) |
| 30 | late | factory | +3.6 (28) | +1.9 (27) | +0.1 (383) | +0.5 (97) |
| 30 | late | fishing_boat | +9.0 (16) | +3.9 (18) | +0.1 (151) | +1.5 (68) |
| 30 | late | crops | +6.1 (291) | +3.1 (128) | +0.1 (158) | +1.5 (80) |

## Schools and housing in 30-round games, by situation (simulated, to the end)

| Phase | Census | Schools vs opponent | School: n, to the end | Housing: n, to the end |
|---|---|---|---|---|
| early | 1200_1600 | ahead | 29, +12.1 | 1, +13.0 |
| early | 1200_1600 | behind | 32, +1.0 | 8, +13.2 |
| early | 1200_1600 | level | 16, +10.6 | 8, +13.0 |
| early | under_1200 | ahead | 15, +2.1 | 1, +15.0 |
| early | under_1200 | behind | 19, +7.5 | 4, +6.2 |
| early | under_1200 | level | 65, +8.9 | 15, -30.6 |
| middle | 1200_1600 | ahead | 154, +2.8 | 98, +7.8 |
| middle | 1200_1600 | behind | 129, +4.6 | 52, +4.6 |
| middle | 1200_1600 | level | 74, +4.7 | 50, +8.6 |
| middle | over_1600 | behind | 21, +4.7 | 8, +1.0 |
| late | 1200_1600 | ahead | 181, +0.2 | 159, +0.2 |
| late | 1200_1600 | behind | 136, +0.9 | 112, +0.8 |
| late | 1200_1600 | level | 173, +0.1 | 166, +0.2 |
| late | over_1600 | ahead | 27, +0.1 | 17, +0.2 |
| late | over_1600 | behind | 49, +1.7 | 17, +5.1 |
| late | under_1200 | ahead | 15, +1.3 | 13, -0.1 |
| late | under_1200 | behind | 19, +0.8 | 18, +0.0 |
| late | under_1200 | level | 26, +0.0 | 26, +0.0 |

## What followed, measured: bought it against didn't, in the same situation

Within each situation (game length, phase, census band, schools against the opponent), the score gap that followed rounds that bought the item minus rounds that didn't, weighted by situation. Measured, so it includes pirates, rebels and the opponent, and also how good a game it already was: read it beside the simulated table.

| Game | Purchase | Rounds that bought it | Next round | 5 rounds | To the end |
|---|---|---|---|---|---|
| 10 | housing | 1,062 | +3.6 | +6.7 | +6.5 |
| 10 | school | 44 | +1.5 | +1.1 | +1.1 |
| 10 | factory | 241 | +2.0 | +3.1 | +3.1 |
| 10 | crops | 2,942 | -0.2 | -0.7 | -1.7 |
| 10 | fishing_boat | 711 | +4.3 | -1.3 | -1.7 |
| 10 | fishing | 2,988 | +3.8 | +5.1 | +7.9 |
| 30 | housing | 257 | +4.7 | +22.4 | +22.3 |
| 30 | school | 679 | +3.6 | +16.1 | +56.2 |
| 30 | factory | 422 | -0.9 | -0.6 | +20.5 |
| 30 | crops | 1,212 | +0.2 | +0.4 | -10.2 |
| 30 | fishing_boat | 163 | -1.2 | -3.0 | -56.2 |
| 30 | fishing | 659 | +5.7 | +24.2 | -4.2 |

## Runs of decisions (measured)

Windows of 10 rounds (30-round games) or 5 (10-round games). The score gap over the window, over the window after it, and from the window's start to the end of the game.

### 30-round games

| Window starts | What it did in the window | n | Gap over the window | The window after | To the end |
|---|---|---|---|---|---|
| early | 1-2 schools | 43 | +22.3 | -27.3 | +3.9 |
| early | 3+ schools | 89 | -7.4 | +40.0 | +45.7 |
| middle | 3+ schools | 134 | +16.3 | +11.1 | +27.4 |
| late | 1-2 schools | 19 | +6.1 | +0.0 | +6.1 |
| late | 3+ schools | 41 | -10.7 | +0.0 | -10.7 |
| early | 0 houses | 51 | -44.5 | +10.0 | -8.8 |
| early | 1 houses | 27 | -5.4 | -81.5 | -134.2 |
| early | 2+ houses | 62 | +38.9 | +27.3 | +65.6 |
| middle | 0 houses | 18 | +51.1 | +2.8 | +53.9 |
| middle | 1 houses | 31 | -2.7 | -7.0 | -9.7 |
| middle | 2+ houses | 91 | -9.2 | +1.8 | -7.4 |
| late | 0 houses | 36 | +24.4 | +0.0 | +24.4 |
| late | 1 houses | 15 | +19.5 | +0.0 | +19.5 |
| late | 2+ houses | 19 | -61.7 | +0.0 | -61.7 |
| early | 0-1 boats bought | 96 | -12.1 | +35.4 | +42.8 |
| early | 2+ boats bought | 44 | +26.3 | -77.2 | -93.4 |
| middle | 0-1 boats bought | 117 | +16.5 | +6.5 | +23.0 |
| middle | 2+ boats bought | 23 | -84.0 | -33.1 | -117.1 |
| late | 0-1 boats bought | 65 | +4.1 | +0.0 | +4.1 |
| early | 0 rounds fished | 76 | -38.9 | +50.4 | +37.5 |
| early | 5+ rounds fished | 63 | +47.7 | -54.1 | -34.8 |
| middle | 0 rounds fished | 81 | +36.5 | +12.4 | +49.0 |
| middle | 5+ rounds fished | 48 | -38.4 | -20.0 | -58.4 |
| late | 0 rounds fished | 42 | +18.0 | +0.0 | +18.0 |
| late | 5+ rounds fished | 19 | -35.5 | +0.0 | -35.5 |

### 10-round games

| Window starts | What it did in the window | n | Gap over the window | The window after | To the end |
|---|---|---|---|---|---|
| early | 0 schools | 1022 | +0.1 | +0.2 | +0.4 |
| middle | 0 schools | 496 | -0.1 | -0.0 | -0.1 |
| middle | 1-2 schools | 18 | +3.5 | +0.2 | +3.7 |
| early | 0 houses | 78 | -29.0 | -9.6 | -38.6 |
| early | 1 houses | 627 | +2.1 | -1.4 | +0.7 |
| early | 2+ houses | 323 | +2.9 | +5.1 | +8.0 |
| middle | 0 houses | 133 | -5.3 | -1.6 | -6.9 |
| middle | 1 houses | 354 | +1.0 | +0.4 | +1.3 |
| middle | 2+ houses | 27 | +13.7 | +2.6 | +16.3 |
| early | 0-1 boats bought | 892 | +1.1 | +2.5 | +3.6 |
| early | 2+ boats bought | 136 | -7.5 | -16.2 | -23.7 |
| middle | 0-1 boats bought | 505 | +0.6 | +0.0 | +0.6 |
| early | 0 rounds fished | 336 | -3.2 | -2.4 | -5.6 |
| early | 1-4 rounds fished | 242 | -9.0 | -7.6 | -16.6 |
| early | 5+ rounds fished | 450 | +7.3 | +5.9 | +13.1 |
| middle | 0 rounds fished | 179 | +3.0 | -2.1 | +0.9 |
| middle | 1-4 rounds fished | 125 | -11.1 | -0.9 | -12.0 |
| middle | 5+ rounds fished | 210 | +4.1 | +2.3 | +6.4 |

