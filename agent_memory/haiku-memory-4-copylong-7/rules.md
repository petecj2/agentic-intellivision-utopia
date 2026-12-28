## Economy
- Follow the planner's purchase list by default; depart only with a concrete reason [planner.departures].
- Keep one fishing boat and send it out after purchases each round [fishing.per_round].
- Send the boat out early in the round, since gold scales with time out [fishing.per_10_seconds].
- Spend fishing gold from the next round [fishing.round_1].
- If the boat is lost, rebuy it first at round start; losses recur, so budget for a rebuy [fishing.boats_lost].
- Replant crops whenever food falls below the cap; expect a steady share of held crops to die each round [crops.deaths_per_round].
- Build factories while income still compounds over many remaining rounds [untested].

## Housing and welfare
- Buy the second house as soon as gold allows [housing.second_house_by_round_6].
- Build schools steadily toward the count that won by two-thirds of the game [schools.two_thirds].
- Once the round score is capped, extra welfare buys add little; prefer other uses of gold when a rebel or planner item is worth more [untested].

## Census
- Keep census low through the middle of the game; avoid extra births when it is already high [census.two_thirds].

## Saving
- Save only when a planner purchase is unaffordable this round [saving.round_margin].
- Never save two rounds in a row; a saving round is usually followed by a stronger round [saving.next_round].
- Do not hold idle gold while the round score is capped and rounds are not being bought; spend it on rebels or useful buildings [saving.round_margin].

## Rebels
- Send rebels with idle gold once the score is capped and no planner purchase is useful [rebels.sent].
- Start sending rebels earlier against a built-up opponent; a late-game rebel hits a crowded island [untested].
- Do not send rebels at an opponent island that is mostly empty; prefer rounds when it holds buildings [untested].
- Always spend idle gold on rebels in the final round [endgame.final_round].

## Stability
- Keep each round's score high and avoid sudden drops in score, since drops trigger rebels against you [untested].
- Final round: spend everything on score and nothing on income [endgame.final_round].
