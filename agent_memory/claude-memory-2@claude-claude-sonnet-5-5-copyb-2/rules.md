## Economy first
- Follow the planner by default; few departures did not hurt, many did not help either [planner.departures]. Depart only for the boat in round 1 or a named reason.
- Round 1: buy a house, a crop and the boat, then fish [fishing.per_round][fishing.round_1].
- Buy the second house early, by round 6 at the latest, and list it first [housing.second_house_by_round_6]. Do not spend gold near the house price on extras.
- Saving is fine only when the planner says so and only for one named item; never chain saving rounds. When fishing gold piles up, spend it on a useful building rather than leaving it idle [saving.round_margin][saving.next_round].
- Keep population growth low, since a smaller census makes points cheaper [census.two_thirds]. Avoid surplus crops and houses beyond the caps.
- Avoid factories in the last 3 rounds [untested].

## Seat awareness
- The left seat has done much worse than the right [record.left_seat][record.right_seat]. As left, a pure planner copy is not enough: look for an edge, such as an earlier second house, spending fishing gold on a hospital, school or factory early for compounding, or one rebel when the opponent island is crowded [untested].
- Games are often decided by a few points; avoid stranded gold.

## Fishing
- Send the boat out every round after purchases, with short buy lists so it fishes longer [fishing.per_round][fishing.per_10_seconds].
- Rebuy a lost boat at once unless it is one of the last two rounds [fishing.boats_lost].
- Skip fishing in the final round, since the gold arrives too late [endgame.final_round].
- In the second-to-last round, consider keeping the boat in harbour if the planner is saving and fishing gold could not be spent anyway [fishing.boats_lost][untested].

## Crops and rebels
- Replant only as many crops as needed to hold the food cap, one to three per round [crops.deaths_per_round]. Never let crop buys delay a planned house.
- Keep every round at 30 or more and avoid drops over 10, since rebels take squares [untested]. Rebuy a destroyed house or boat first.
- Rebels have not decided results [rebels.sent]. Use one only if gold is spare, the opponent island is crowded and it is not the final round.

## Endgame
- Last round: spend everything on points, not income [endgame.final_round].
- From 3 rounds out, plan gold so the final round buys whole items instead of stranding gold on crops [endgame.final_round].
