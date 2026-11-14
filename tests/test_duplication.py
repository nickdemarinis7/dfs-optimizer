from __future__ import annotations

import unittest
from dataclasses import replace

from dfs_optimizer.models import ContestFormat, Platform
from dfs_optimizer.services.duplication import estimate_lineup_duplication_risk
from test_classic_optimizer import make_slate
from dfs_optimizer.optimization import generate_classic_lineups


class DuplicationRiskTests(unittest.TestCase):
    def test_chalky_full_salary_lineup_has_more_pressure(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        lineup = generate_classic_lineups(slate, matches, 1)[0]
        chalky = replace(lineup, entries=tuple(
            replace(
                entry,
                projection=replace(entry.projection, projected_ownership=35),
            )
            for entry in lineup.entries
        ))
        differentiated = replace(
            lineup,
            salary=lineup.salary - 1_500,
            entries=tuple(
                replace(
                    entry,
                    projection=replace(entry.projection, projected_ownership=4),
                )
                for entry in lineup.entries
            ),
        )

        high = estimate_lineup_duplication_risk(
            chalky, Platform.DRAFTKINGS, ContestFormat.CLASSIC
        )
        low = estimate_lineup_duplication_risk(
            differentiated, Platform.DRAFTKINGS, ContestFormat.CLASSIC
        )

        self.assertGreater(high.score, low.score)
        self.assertEqual(high.tier, "High")
        self.assertEqual(low.low_owned_players, len(lineup.entries))

    def test_missing_ownership_is_reported_as_unknown(self) -> None:
        slate, matches = make_slate(Platform.FANDUEL)
        lineup = generate_classic_lineups(slate, matches, 1)[0]

        result = estimate_lineup_duplication_risk(
            lineup, Platform.FANDUEL, ContestFormat.CLASSIC
        )

        self.assertEqual(result.tier, "Unknown")
        self.assertIsNone(result.average_ownership)


if __name__ == "__main__":
    unittest.main()
