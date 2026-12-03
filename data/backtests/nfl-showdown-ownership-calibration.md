# NFL Single Game ownership calibration audit

Leave-one-slate-out validation: each ownership forecast is corrected using only the other saved slates from the same platform and format.

| Platform | Run | Training slates | Players | Baseline MAE | Calibrated MAE | MAE change | Baseline corr. | Calibrated corr. |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| draftkings | 20261019T000439Z-draftkings-single_game-1f86a0 | 9 | 20 | 13.91 | 13.85 | -0.06 | 0.758 | 0.758 |
| draftkings | 20261019T235456Z-draftkings-single_game-b490a7 | 9 | 22 | 13.73 | 13.78 | +0.05 | 0.779 | 0.760 |
| draftkings | 20261022T234528Z-draftkings-single_game-0aa365 | 9 | 28 | 7.85 | 7.65 | -0.20 | 0.908 | 0.907 |
| draftkings | 20261025T225106Z-draftkings-single_game-d847be | 9 | 26 | 10.42 | 10.19 | -0.23 | 0.773 | 0.780 |
| draftkings | 20261027T000306Z-draftkings-single_game-5474b9 | 9 | 26 | 9.11 | 9.61 | +0.49 | 0.882 | 0.876 |
| draftkings | 20261106T001955Z-draftkings-single_game-227e8f | 9 | 31 | 7.86 | 8.23 | +0.37 | 0.883 | 0.874 |
| draftkings | 20261109T010034Z-draftkings-single_game-52c47e | 9 | 23 | 13.95 | 13.68 | -0.27 | 0.768 | 0.764 |
| draftkings | 20261110T003510Z-draftkings-single_game-d214b7 | 9 | 26 | 10.18 | 10.02 | -0.16 | 0.842 | 0.846 |
| draftkings | 20261115T141631Z-draftkings-single_game-d31ca6 | 9 | 27 | 10.81 | 10.82 | +0.02 | 0.826 | 0.820 |
| draftkings | 20261117T003100Z-draftkings-single_game-feb683 | 9 | 30 | 14.62 | 14.47 | -0.15 | 0.621 | 0.626 |
| fanduel | 20261018T235555Z-fanduel-single_game-6968b1 | 9 | 20 | 10.65 | 10.64 | -0.01 | 0.859 | 0.852 |
| fanduel | 20261019T235945Z-fanduel-single_game-428044 | 9 | 26 | 10.61 | 10.87 | +0.26 | 0.819 | 0.806 |
| fanduel | 20261022T234755Z-fanduel-single_game-90b069 | 9 | 28 | 6.56 | 6.56 | +0.00 | 0.940 | 0.938 |
| fanduel | 20261025T225737Z-fanduel-single_game-4eea26 | 9 | 25 | 9.60 | 9.44 | -0.16 | 0.845 | 0.853 |
| fanduel | 20261026T235954Z-fanduel-single_game-f78e3b | 9 | 29 | 8.97 | 9.38 | +0.41 | 0.834 | 0.820 |
| fanduel | 20261106T002621Z-fanduel-single_game-962b4a | 9 | 33 | 7.43 | 7.80 | +0.36 | 0.873 | 0.870 |
| fanduel | 20261109T010528Z-fanduel-single_game-1ae56a | 9 | 24 | 15.58 | 15.70 | +0.11 | 0.636 | 0.623 |
| fanduel | 20261110T003338Z-fanduel-single_game-61a799 | 9 | 29 | 10.29 | 10.15 | -0.13 | 0.714 | 0.720 |
| fanduel | 20261115T142008Z-fanduel-single_game-f0c149 | 9 | 25 | 10.73 | 10.63 | -0.10 | 0.827 | 0.819 |
| fanduel | 20261117T003611Z-fanduel-single_game-05a734 | 9 | 33 | 12.61 | 12.71 | +0.09 | 0.646 | 0.645 |

## Aggregate

- **Draftkings**: 10 slates; mean ownership MAE 11.24 → 11.23; calibration improved 6 of 10 held-out slates.
- **Fanduel**: 10 slates; mean ownership MAE 10.30 → 10.39; calibration improved 4 of 10 held-out slates.

## Decision

The held-out aggregate did not improve on every platform. **Do not enable this calibration ledger in live generation.**
Calibration remains platform- and format-specific.
