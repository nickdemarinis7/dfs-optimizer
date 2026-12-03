# NFL Classic ownership-guard shadow backtest

Each saved slate was rebuilt twice from the same archived salary file, projections, and context: legacy ownership behavior and the new automatic ownership guard. Both portfolios use the same deterministic sequential three-lineup audit path and were scored against the same final standings.

| Platform | Run | Field | Legacy best | Guarded best | Score change | Legacy avg finish | Guarded avg finish | Own. change | Sub-5% change | Relaxation |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| draftkings | 20261018T164133Z-draftkings-classic-d41d16 | 158,904 | top 71.8% | top 71.8% | +0.00 | top 89.0% | top 89.0% | 0.00 → 0.00 | 9.00 → 9.00 | skipped—coverage below 75% |
| draftkings | 20261025T164951Z-draftkings-classic-492341 | 147,058 | top 14.4% | top 33.3% | -13.70 | top 43.7% | top 39.9% | 9.64 → 9.52 | 1.00 → 1.33 | none |
| draftkings | 20261108T185149Z-draftkings-classic-96f78d | 147,058 | top 32.8% | top 32.8% | +0.00 | top 66.5% | top 61.5% | 8.43 → 8.62 | 2.67 → 2.33 | low-owned allowance |
| draftkings | 20261115T170840Z-draftkings-classic-f78bfe | 147,058 | top 61.4% | top 68.2% | -5.70 | top 80.7% | top 82.2% | 11.43 → 11.39 | 1.00 → 1.00 | none |
| fanduel | 20261018T163337Z-fanduel-classic-3dc1e4 | 93,698 | top 57.2% | top 57.2% | +0.00 | top 76.1% | top 76.1% | 0.00 → 0.00 | 9.00 → 9.00 | skipped—coverage below 75% |
| fanduel | 20261025T164514Z-fanduel-classic-172a67 | 547,771 | top 38.9% | top 38.9% | +0.00 | top 54.7% | top 54.7% | 9.89 → 9.89 | 1.00 → 1.00 | none |
| fanduel | 20261108T175818Z-fanduel-classic-529c0f | 85,492 | top 46.3% | top 46.3% | +0.00 | top 69.1% | top 69.1% | 10.46 → 10.46 | 1.00 → 1.00 | none |

## Aggregate

| Platform | Slates | Better best lineup | Mean score change | Median best finish change | Average ownership change | Sub-5% change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| draftkings | 4 | 0/4 | -4.85 | +3.4 pp | +0.01 pp | +0.00 |
| fanduel | 3 | 0/3 | +0.00 | +0.0 pp | +0.00 pp | +0.00 |

Guard relaxation frequency: low-owned allowance: 1, none: 4, skipped—coverage below 75%: 2

## Decision

The guard improved the best lineup on **0 of 5** usable slates and changed average projected ownership by **+0.01 percentage points**.

**Do not enable the hard ownership guard in live generation yet.** The season-level actual-ownership audit identifies excessive contrarianism, but the archived projected-ownership values do not track that signal closely enough for a hard threshold to solve it. Calibrating estimated ownership against final contest ownership is the required next step.
