Core
- Follow the code planner's purchases; departing from it has the clearest losing pattern [planner.departures].
- Depart only for a concrete reason the planner cannot see, such as a sunk boat or a real opponent threat [planner.departures] [fishing.boats_lost].
- Judge the boat over several rounds, never on round 1 alone [fishing.round_1].

Opening and food
- Buy food to its cap and housing first, since they are the cheapest points [crops.deaths_per_round].
- Buy a fishing boat early and send it out after purchases are done [fishing.per_round] [fishing.per_10_seconds].
- Get a second house by round 6 even against planner advice; a late second house has lost badly [housing.second_house_by_round_6].
- Replant crops as they die to hold food at its cap [crops.deaths_per_round].

Saving
- Save only when the planner says so; a save round should be followed by a purchase round unless the planner again advises saving [saving.round_margin] [saving.next_round].
- Saving rounds still trail on margin, so avoid long stretches of saving [saving.round_margin].
- Do not save for a house when a planner-approved purchase is affordable [saving.round_margin].
- Spend gold left over after food is capped on a house or factory when the planner allows it, rather than carrying idle gold [saving.round_margin] [untested].

Score health
- Keep each round at 30 or above and avoid drops of more than 10 from the previous round, since both cost squares to rebels [untested].
- If the boat is sunk, rebuild it at once while many rounds remain, and refill food first so the score does not fall [fishing.boats_lost] [crops.deaths_per_round].
- Keep the census low where possible, since a smaller population makes every point cheaper [census.two_thirds].

Rebels
- Do not send rebels; they have lost whenever sent [rebels.sent].

Factories and endgame
- Build factories only when several rounds remain to repay them [untested].
- In the final round, spend all gold on this round's score and buy nothing for future income [endgame.final_round].
- Expect the final round to be the weakest margin and do not compensate with risky departures [endgame.final_round].

Seats
- Push economy and food early on both seats; the right seat has the weaker record [record.right_seat] [record.overall].
