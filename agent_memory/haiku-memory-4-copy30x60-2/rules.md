## Opening
- Follow the planner's opening through the early rounds; departures before the mid-game have lost badly [planner.departures].
- Buy a fishing boat early and send it out once purchases are done [fishing.per_round].
- Keep food at its cap with crops and replant as they die [crops.deaths_per_round].
- Build factories early for compounding income [untested].

## Boats
- Replace a lost boat as soon as gold covers it, since food and fishing income depend on it [fishing.boats_lost].
- Keep the boat out every round; fishing gold is steady from round one [fishing.round_1].
- Send the boat out early in the round; gold scales with time out [fishing.per_10_seconds].

## Mid game
- Keep census down: once food is capped, stop adding crops, since extra crops only raise births [census.two_thirds, crops.deaths_per_round].
- Get a second house by midgame [housing.second_house_by_round_6].
- Build schools steadily; aim for eight or more by two-thirds of the game [schools.two_thirds].
- Save idle gold when next round's purchase is clearly worth more than buying now [saving.round_margin, saving.next_round].
- Avoid round-score drops of more than ten, which trigger rebels against you [untested].

## Departures
- Depart from the planner only with a stated reason such as a lost boat or a real threat, and not before round ten [planner.departures].

## Rebels
- Send rebels when score is capped and food is covered, aimed at the opponent's most built-up island [rebels.sent, census.two_thirds].
- Otherwise do not send rebels while useful purchases remain [rebels.sent].

## Endgame
- Final round: spend everything on points and buy nothing for income [endgame.final_round].
- Stop buying income items when too few rounds remain to repay them [untested].
