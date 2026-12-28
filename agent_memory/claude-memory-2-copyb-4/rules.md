## Opening
- Buy housing and crops first; they are the cheapest score [saving.round_margin].
- Buy a fishing boat early and send it out once purchases are done [fishing.round_1, fishing.per_round].
- Keep the boat out for the whole round; output scales with time out [fishing.per_10_seconds].
- Aim for a second house early, not late [housing.second_house_by_round_6].

## Each round
- Follow the planner's purchases by default [planner.departures].
- Depart from the planner only for a concrete reason it cannot see, such as a lost boat or a point it misses [planner.departures].
- Do not save for two or more rounds in a row unless the saved gold buys a named house or school next round [saving.round_margin, saving.next_round].
- Do not let a planner save suggestion stand when a purchase that adds score is affordable now [saving.round_margin].
- Replant crops as they die to keep food at its cap [crops.deaths_per_round].
- If the boat is lost, rebuy it at the first affordable moment and send it out again [fishing.boats_lost].
- Keep each round's score high and avoid sudden drops in score, which trigger rebels [untested].
- Do not cut housing or birth-raising buys just to hold census down [census.two_thirds].

## Endgame
- Stop saving two rounds before the end [saving.round_margin].
- In the final round never save and never buy for income; spend every gold on points, even if the planner suggests saving [endgame.final_round].
- Keep the boat fishing in the final round only if it has no cost to purchases [fishing.per_round, endgame.final_round].

## Rebels
- Do not send rebels by default [rebels.sent].
- Consider rebels only at a crowded opponent island with spare gold [untested].
