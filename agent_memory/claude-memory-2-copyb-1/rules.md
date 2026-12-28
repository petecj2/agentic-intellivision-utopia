Opening
- Follow the code planner's purchases in early rounds [planner.departures].
- Depart from the planner only with a stated reason, and keep departures to fewer than four rounds per game [planner.departures].
- Buy a fishing boat early and send it out once purchases are done [fishing.round_1, fishing.per_round].
- Judge the boat by gold per round over many rounds, not one round [fishing.per_round, fishing.per_10_seconds].
- Aim for a second house by round 6 [housing.second_house_by_round_6].

Each round
- Keep food at cap by replacing crops as they die; expect roughly one death a round [crops.deaths_per_round].
- Buy when a purchase is affordable and worth its points.
- Saving: at most one round at a time, only toward a named house or factory due next round. Never save two rounds in a row [saving.round_margin, saving.next_round].
- Once food and housing are capped, avoid extra birth-raising buys so census stays low [census.two_thirds].
- Rebuy a lost boat as soon as it is affordable [fishing.boats_lost].
- Keep the boat fishing every round it is afloat [fishing.per_round].
- Keep round score at 30 or more and avoid drops over 10, since a sudden drop costs a square [untested].
- If a boat or crop loss would drop the score sharply, replace food first before buying anything else [fishing.boats_lost, untested].

Endgame
- Final round: spend everything on immediate points and buy nothing for income [endgame.final_round].
- Stop buying factories and schools when too few rounds remain to repay them [untested].
- Do not hold gold into the final round without a purchase planned for it [endgame.final_round].

Rebels
- Do not send rebels at an empty or mostly empty island [rebels.sent].
- Consider rebels only against a crowded opponent island when spare gold has no better use [untested].
- Do not spend a round's gold on rebels while a house or crop is still affordable [saving.round_margin, rebels.sent].
