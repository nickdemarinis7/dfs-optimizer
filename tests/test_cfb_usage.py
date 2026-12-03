from __future__ import annotations

import unittest

from dfs_optimizer.data_sources.cfb_usage import (
    CFBPlayerUsage,
    cfb_player_usage_snapshot,
    load_cfb_player_usage_snapshot,
    parse_cfb_player_usage,
)
from dfs_optimizer.models import (
    ContestFormat, Platform, Player, Position, Projection, Slate, Sport,
)
from dfs_optimizer.services.cfb_usage import apply_cfb_player_usage


class CFBUsageTests(unittest.TestCase):
    def test_parser_and_snapshot_round_trip(self) -> None:
        parsed = parse_cfb_player_usage([{
            "season": 2026,
            "id": 123,
            "name": "Example Runner",
            "position": "RB",
            "team": "Example State",
            "conference": "SEC",
            "usage": {
                "overall": .3,
                "pass": .12,
                "rush": .42,
                "firstDown": .4,
                "secondDown": .3,
                "thirdDown": .2,
                "standardDowns": .36,
                "passingDowns": .18,
            },
        }])

        self.assertEqual(parsed[0].player_id, "123")
        self.assertEqual(parsed[0].rush_usage, .42)
        self.assertEqual(
            load_cfb_player_usage_snapshot(cfb_player_usage_snapshot(parsed)),
            parsed,
        )

    def test_bounded_adjustment_penalizes_low_role_and_rewards_high_role(self) -> None:
        players = (
            Player("low", "Low Receiver", Position.WR, (Position.WR,), 5000,
                   "AAA", "BBB", "AAA@BBB"),
            Player("high", "High Runner", Position.RB, (Position.RB,), 7000,
                   "BBB", "AAA", "AAA@BBB"),
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, players,
            "DKSalaries.csv", Sport.CFB,
        )
        projections = (
            Projection("Low Receiver", "AAA", 10, "low", floor=5, ceiling=20),
            Projection("High Runner", "BBB", 20, "high", floor=10, ceiling=30),
        )
        rows = (
            _usage("Low Receiver", "AAA", "WR", pass_usage=.04),
            _usage("High Runner", "BBB", "RB", rush_usage=.45),
        )

        adjusted, details = apply_cfb_player_usage(slate, projections, rows)
        by_id = {item.platform_id: item for item in adjusted}

        self.assertEqual(by_id["low"].projected_points, 8.8)
        self.assertEqual(by_id["high"].projected_points, 20.8)
        self.assertEqual(len(details), 2)

    def test_does_not_match_unique_same_name_player_from_another_school(self) -> None:
        player = Player(
            "uw-wr", "Austin Simmons", Position.WR, (Position.WR,), 3000,
            "UW", "IU", "UW@IU",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,),
            "DKSalaries.csv", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 8, player.platform_id,
            floor=2, ceiling=14,
        )
        missouri_qb = _usage(
            "Austin Simmons", "Missouri", "QB", pass_usage=.977,
        )

        adjusted, details = apply_cfb_player_usage(
            slate, (projection,), (missouri_qb,), {"UW": "Washington"}
        )

        self.assertEqual(adjusted, (projection,))
        self.assertEqual(details, ())

    def test_allows_unique_same_school_wr_te_position_difference(self) -> None:
        player = Player(
            "gt-flex", "Chris Corbo", Position.WR, (Position.WR,), 3300,
            "GT", "WAKE", "GT@WAKE",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,),
            "DKSalaries.csv", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 10, player.platform_id,
            floor=2, ceiling=16,
        )
        provider_te = _usage(
            "Chris Corbo", "Georgia Tech", "TE", pass_usage=.04,
        )

        adjusted, details = apply_cfb_player_usage(
            slate, (projection,), (provider_te,), {"GT": "Georgia Tech"}
        )

        self.assertEqual(adjusted[0].projected_points, 8.8)
        self.assertEqual(len(details), 1)

    def test_low_overall_involvement_penalizes_rotational_receiver(self) -> None:
        player = Player(
            "wr", "Rotational Receiver", Position.WR, (Position.WR,), 3900,
            "WVU", "UH", "UH@WVU",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,),
            "DKSalaries.csv", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 8, player.platform_id,
            floor=2, ceiling=17,
        )
        row = _usage(
            player.name, "West Virginia", "WR",
            pass_usage=.155, overall=.05,
        )

        adjusted, details = apply_cfb_player_usage(
            slate, (projection,), (row,), {"WVU": "West Virginia"}
        )

        self.assertAlmostEqual(adjusted[0].projected_points, 7.04)
        self.assertEqual(details[0].factor, .88)
        self.assertIn("total offensive", details[0].reason)


def _usage(
    name: str,
    team: str,
    position: str,
    *,
    pass_usage: float = 0,
    rush_usage: float = 0,
    overall: float | None = None,
) -> CFBPlayerUsage:
    return CFBPlayerUsage(
        2026, "1", name, position, team, "",
        max(pass_usage, rush_usage) if overall is None else overall,
        pass_usage, rush_usage,
        0, 0, 0, 0, 0,
    )


if __name__ == "__main__":
    unittest.main()
