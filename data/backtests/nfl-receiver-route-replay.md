# NFL receiver route replay

Join the [route observations](nfl-receiver-route-observations.csv) and [pre-lock rotation evidence](nfl-receiver-rotation-evidence.csv) by game ID, team, and player. Route observations are postgame measurements. For a forecast, use only observations from games completed before the target game's lock. A blank field means the metric is unavailable. Dropback denominators retain their source because the supplied reports and counts may use different definitions.

## Omar Cooper Jr. against Kansas City

The Nov. 8 DraftKings archive was saved at 12:56 p.m. ET for a 1 p.m. ET kickoff. Its salary CSV marked Garrett Wilson OUT and its player context listed Cooper as depth 2 and questionable with the active flag set. The run applied a 1.35 fantasy-point multiplier for the opening.

Cooper had 12 targets on 51 routes across the two earlier PFF reports that show him. At the same usage per dropback, a 33-dropback illustration yields 6 targets. The immediately preceding Las Vegas game is a material coverage gap. Cooper played 50 offensive snaps in the local snap file, and his row is absent from the supplied receiving report. His route count is also unavailable for the 11-target Kansas City game. The six-target illustration is therefore sensitive to which prior games have coverage.

For a larger replay, compare the archived-input historical target baseline with recent routes per team dropback and regressed targets per route, using the same pregame dropback forecast in both variants where applicable. Add pre-lock rotation evidence as a separate comparison. Evaluate matched players across held-out slates and report coverage, target MAE, and signed bias for the rotation-change subgroup. One linked case can illustrate the failure mode. It gives no estimate of whether a rotation adjustment generalizes.

## Archived vacancy screening replay

The replay used 13 WR cases across Weeks 7, 9, 10, and 11 from seven archived runs. Each player/team/week was counted once, preferring DraftKings where both platforms qualified. Each case had a recorded next-healthy-WR uplift and an unavailable same-team WR with a reconstructed baseline of at least four targets. Results came from local weekly targets. No parameters were fitted to the scored weeks.

Each simulation drew 10,000 player target counts. The volume input was the team's last three pregame pass-attempt totals from the archived snapshot. The fixed-volume version used their rounded mean. Both used the historical target forecast divided by the mean attempts as the per-attempt target probability. The uplift version scaled that probability using the archive's fantasy-point multiplier as a target proxy. This screening replay uses individual binomial draws. The joint receiver-allocation simulator requires richer rotation inputs.

| Forecast | Target MAE | Brier, 3 or fewer | Brier, 8 or more |
| --- | ---: | ---: | ---: |
| Historical point forecast | 2.18 | | |
| Fixed volume | 2.23 | 0.237 | 0.236 |
| Variable volume | 2.08 | 0.240 | 0.234 |
| Variable volume plus archived uplift proxy | 2.31 | 0.223 | 0.248 |

Lower is better for all metrics. Five of 13 cases had three or fewer targets and three of 13 had eight or more. Variable volume predicted 45% and 15% on average for those events, compared with observed rates of 38% and 23%.

Three cases had any prior route data in the curated set. Omar Cooper Jr. and Makai Lemon each had two observations. Darius Cooper had one. Omar was the only case with both a curated pre-lock rotation event and prior routes, and his immediately preceding game was missing routes. This leaves insufficient overlap to evaluate the joint rotation model or measure improvement in lineup selection.
