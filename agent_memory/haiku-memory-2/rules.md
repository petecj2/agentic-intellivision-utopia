## Opening
- Buy the planner's purchases each round, housing and crops first [saving.round_margin].
- Buy a fishing boat early and send it out once the round's purchases are done [fishing.per_round].
- Expect little boat gold in round 1 and still buy it [fishing.round_1].
- Get a second house by round 6 [housing.second_house_by_round_6].

## Mid game
- Follow the planner's purchases by default; depart only for a reason it cannot see, and only after several rounds of play [planner.departures].
- Save for at most one named next-round purchase, never two rounds running [saving.round_margin, saving.next_round].
- Replant dying crops in the same round [crops.deaths_per_round].
- Keep the boat fishing for as much of each round as possible [fishing.per_10_seconds].
- Rebuy a lost boat in the same round while enough rounds remain to repay its cost [fishing.boats_lost, fishing.per_round].
- Bring the boat home when loss looks likely [fishing.boats_lost].
- Add factories and schools when gold allows, since income compounds [untested].
- Once food and housing are at their caps, buy factories while enough rounds remain to repay them [untested].

## Score safety
- Keep each round at or above the safe threshold and avoid sudden drops [untested].
- When the score drops sharply, find the cause before the next round [untested].

## Rebels
- Do not send rebels; sent-rebel games did worse [rebels.sent].

## Endgame
- In the final round spend everything on score and buy nothing for income [endgame.final_round].
- Do not buy a boat in the final round [fishing.per_round].
- Send the boat out in the final round only if it is safe [fishing.boats_lost].
