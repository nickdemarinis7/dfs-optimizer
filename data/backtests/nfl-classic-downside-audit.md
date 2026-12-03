# NFL Classic downside-concentration audit

This audit evaluates the proposed lineup-level downside rule against the five
NFL Classic slates with both a saved run package and player-level actuals in
`data/calibration/nfl-classic-season.json`.

The downside classification is intentionally limited to sub-15-point running
backs, wide receivers, and tight ends with at least one of:

- a modeled bust probability of 45% or greater;
- a floor no greater than 25% of the median projection; or
- a current-opportunity grade of Watch or Fragile.

## Retrospective results

| Run | Platform | Best actual lineup | Downside players in best lineup |
| --- | --- | ---: | ---: |
| 20261025T164514Z-fanduel-classic-172a67 | FanDuel | 102.30 | 0 skill players |
| 20261108T175818Z-fanduel-classic-529c0f | FanDuel | 120.52 | 2 |
| 20261025T164951Z-draftkings-classic-492341 | DraftKings | 137.30 | 2 |
| 20261108T185149Z-draftkings-classic-96f78d | DraftKings | 126.04 | 1 |
| 20261115T170840Z-draftkings-classic-f78bfe | DraftKings | 155.02 | 0 |

A one-player cap would have removed the best historical lineup on two of five
slates. A two-player cap retains every best lineup in the saved sample while
preventing the clearest three-or-more downside cluster. The production default
is therefore two; the broader classification, rather than a harsher cap, is the
change supported by the evidence.

## Projection-error feedback decision

The calibration file currently contains two FanDuel and three DraftKings NFL
Classic slates. Player residuals must not be pooled across platforms because
the scoring systems differ. Automatic player-specific projection correction
therefore remains inactive until at least four comparable slates exist for the
same platform and contest format. This avoids fitting ordinary weekly variance.

## Showdown scenario decision

The Cincinnati-Washington portfolios already contained secondary-role paths:
Samaje Perine, Dohnte Meyers, and Treylon Burks appeared together on DraftKings,
while Drew Stevens and Van Jefferson appeared together on FanDuel. The issue was
not the absence of a value-breakout construction; it was that the particular
values who hit were different. No forced Antonio Williams-style construction
was added from a single result.
