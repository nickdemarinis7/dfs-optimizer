# NFL Classic ownership calibration audit

Leave-one-slate-out validation: each ownership forecast is corrected using only the other saved slates from the same platform and format.

| Platform | Run | Training slates | Players | Baseline MAE | Calibrated MAE | MAE change | Baseline corr. | Calibrated corr. |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| draftkings | 20261025T164951Z-draftkings-classic-492341 | 2 | 227 | 3.34 | 3.23 | -0.11 | 0.584 | 0.654 |
| draftkings | 20261108T185149Z-draftkings-classic-96f78d | 2 | 253 | 2.79 | 2.75 | -0.04 | 0.542 | 0.603 |
| draftkings | 20261115T170840Z-draftkings-classic-f78bfe | 2 | 225 | 3.14 | 3.05 | -0.09 | 0.458 | 0.501 |
| fanduel | 20261025T164514Z-fanduel-classic-172a67 | 1 | 251 | 3.12 | 3.02 | -0.10 | 0.591 | 0.669 |
| fanduel | 20261108T175818Z-fanduel-classic-529c0f | 1 | 254 | 2.80 | 2.82 | +0.02 | 0.599 | 0.656 |

## Aggregate

- **Draftkings**: 3 slates; mean ownership MAE 3.09 → 3.01; calibration improved 3 of 3 held-out slates.
- **Fanduel**: 2 slates; mean ownership MAE 2.96 → 2.92; calibration improved 1 of 2 held-out slates.

The generated JSON records are the historical ownership ledger consumed automatically by live generation. Calibration remains platform- and format-specific.
