**Planner**
- Follow the code planner's purchases by default [planner.departures].
- Depart from the planner only for a concrete reason it cannot see, such as a lost boat or a school gap against the opponent [planner.departures].
- Do not depart early in the game as a habit [planner.departures].

**Fishing boat**
- Buy a factory and a fishing boat early, then send the boat out once purchases are done [fishing.per_round].
- Send the boat out early in the round; gold rises with time out [fishing.per_10_seconds].
- Do not overreact to a weak round 1 [fishing.round_1].
- Expect the boat to be lost; rebuy it first, before any non-food purchase [fishing.boats_lost].
- Keep the boat fishing through the final round if it is alive [fishing.per_round].

**Food and housing**
- Keep food at its cap with crops and replant as they die [crops.deaths_per_round].
- Buy a second house without waiting for a deadline [housing.second_house_by_round_6].
- Once food and housing are capped, spend spare gold on factories or schools rather than holding it [saving.round_margin].

**Saving**
- Save only when the next round's purchase is clearly better, never as a habit [saving.round_margin].
- A saving round is followed by a stronger round [saving.next_round].

**Census and schools**
- Do not suppress census growth; keep food and housing capped and let births run [census.two_thirds].
- Match the opponent's school count by the two-thirds mark; a school gap is the costliest error [schools.two_thirds].
- Check the opponent's school count every round and close any gap before adding factories [schools.two_thirds].
- Schools and hospitals also multiply factories, so add them once factories exist [untested].

**Rebels**
- Send rebels at a crowded opponent island when gold is idle, never at an empty one [rebels.sent].
- Do not spend gold on rebels while a boat or house rebuy is still pending [untested].

**Endgame**
- In the final round, spend everything on score and buy nothing for income [endgame.final_round].
- The lead is built in earlier rounds, so protect score and income before the last rounds [endgame.final_round].
