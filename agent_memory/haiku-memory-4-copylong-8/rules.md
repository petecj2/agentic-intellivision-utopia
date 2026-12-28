## Economy
- Follow the planner's purchases each round unless a cited reason applies [planner.departures]
- Send the boat out after purchases every round it survives [fishing.per_round, fishing.per_10_seconds]
- Expect the boat to be lost sometimes, and keep crops covering food meanwhile [fishing.boats_lost, crops.deaths_per_round]
- Rebuild a lost boat early while many rounds remain [fishing.boats_lost, fishing.per_round]
- Check for visible pirates before sending the boat out [fishing.boats_lost]
- Buy the second house by round six and do not leave gold idle past that [housing.second_house_by_round_6]
- Save only when the next purchase is unaffordable, not as a default [saving.round_margin, saving.next_round]

## Score targets
- Build toward seven or more schools by two-thirds of the game [schools.two_thirds]
- Keep census down: skip extra hospitals and crops once food and welfare are covered [census.two_thirds]
- Keep round score at the cap or near it, and avoid sudden drops that bring rebels [saving.round_margin]

## Capped score and rebels
- Once your score sits at the cap, spend idle gold on schools and crops that protect the cap, then on rebels [rebels.sent, endgame.final_round]
- Each round with leftover gold, send rebels at the opponent's island when it has built-up squares; never at empty ground [rebels.sent]
- Keep a crop for food insurance while rebels are sent [crops.deaths_per_round]
- Do not spend gold on rebels ahead of a needed school or crop [endgame.final_round]

## Late game
- Final round: spend all gold on this round's score and buy nothing for income [endgame.final_round]

## Always
- Before learning from a game, check its logged scores for impossible values or a zero result; do not change rules from a corrupt record [untested]
- Play the same plan on either seat [record.left_seat, record.right_seat][untested]
