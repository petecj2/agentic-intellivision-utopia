## Opening
- Round 1: buy housing, a couple of crops, and a fishing boat if affordable, then fish [fishing.per_round] [fishing.round_1].
- Get a second house by about round 6; it correlated with winning [housing.second_house_by_round_6] (thin evidence). Prioritise saving gold for it over trickle crop buys.

## Fishing
- Send the boat out every round after purchases are done; finish purchases fast [fishing.per_10_seconds] [fishing.per_round].
- Boat loss ended fishing in a lost game [fishing.boats_lost]. If the boat is lost and gold allows, rebuy one (cheap, feeds people, earns GDP) rather than going without [fishing.per_round] [untested].
- Delay steering the boat out in the early seconds of round 1 only if purchases are unfinished; otherwise go immediately [fishing.round_1].

## Crops
- Replant only as many crops as the food cap needs; they die each round [crops.deaths_per_round]. Avoid spending every round on 1-2 crops while gold sits idle.
- Extra crops only raise birth rate and make later points pricier [untested].

## Economy
- Follow the planner by default. Idle saving rounds scored worse than buying rounds [saving.round_margin], so do not stay in long save streaks: convert gold to housing, a factory, or a school/hospital as soon as affordable [saving.next_round].
- Try one early factory with a school or hospital to measure payoff, if at least 6 rounds remain [untested].

## Rebels
- Rebels never sent [rebels.sent]. Send one only when the opponent island is crowded and I have spare gold [untested].
- Keep each round's score at 30+ and avoid drops over 10.

## Endgame
- Final round: spend everything on points, usually housing; with too little gold for housing, buy crops only if food is below cap [endgame.final_round].
- Stop buying income items about two rounds before the end.
