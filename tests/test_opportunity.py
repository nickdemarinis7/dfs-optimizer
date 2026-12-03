from __future__ import annotations

import unittest

from dfs_optimizer.models import (
    ContestFormat, Platform, Player, Position, Projection, Slate, Sport,
)
from dfs_optimizer.services.opportunity import apply_opportunity_risk
from dfs_optimizer.services.player_context import PlayerContext


class OpportunityRiskTests(unittest.TestCase):
    def test_cfb_compressed_range_retains_simulation_uncertainty(self) -> None:
        player = Player(
            "wr1", "Compressed Receiver", Position.WR,
            (Position.WR, Position.FLEX), 7000, "BYU", "KU", "BYU@KU",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.CLASSIC, (player,), "test", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 16, platform_id=player.platform_id,
            floor=16, ceiling=16, p10=16, p25=16, p75=16, p90=16,
            bust_probability=.2, sample_size=5, opportunity_stability=.9,
        )

        adjusted, _ = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext("wr1", 1, None, None, True),),
        )

        self.assertLess(adjusted[0].floor, adjusted[0].projected_points)
        self.assertGreater(adjusted[0].p75, adjusted[0].projected_points)
        self.assertGreater(adjusted[0].ceiling, adjusted[0].p75)

    def test_fragile_backup_role_widens_downside_without_changing_median(self) -> None:
        starter = Player(
            "te1", "Starter", Position.TE, (Position.TE, Position.FLEX),
            6000, "LV", "NE", "LV@NE",
        )
        player = Player(
            "te2", "Former Starter", Position.TE, (Position.TE, Position.FLEX),
            3000, "LV", "NE", "LV@NE",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (starter, player), "test"
        )
        projection = Projection(
            player.name, player.team, 7, platform_id=player.platform_id,
            floor=2, ceiling=15, p10=1, p25=3, p75=10, p90=16,
            bust_probability=.35, opportunity_stability=.20,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (
                PlayerContext("te1", 1, None, None, True),
                PlayerContext("te2", 2, None, None, True),
            ),
        )

        self.assertEqual(adjusted[0].projected_points, 7)
        self.assertLess(adjusted[0].floor, projection.floor)
        self.assertLess(adjusted[0].ceiling, projection.ceiling)
        self.assertGreaterEqual(adjusted[0].bust_probability, .65)
        self.assertEqual(assessments[0].tier, "Fragile")
        self.assertIn("TE2", " ".join(assessments[0].reasons))

    def test_current_starter_with_held_opportunity_remains_strong(self) -> None:
        player = Player(
            "wr1", "Starter", Position.WR, (Position.WR, Position.FLEX),
            7000, "BUF", "NE", "BUF@NE",
        )
        slate = Slate(Platform.FANDUEL, ContestFormat.CLASSIC, (player,), "test")
        projection = Projection(
            player.name, player.team, 15, platform_id=player.platform_id,
            floor=8, ceiling=24, p10=5, p25=9, p75=19, p90=25,
            bust_probability=.15, opportunity_stability=.95,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext("wr1", 1, None, None, True),),
        )

        self.assertEqual(adjusted, (projection,))
        self.assertEqual(assessments[0].tier, "Strong")

    def test_replacement_qb_is_not_penalized_when_qb1_is_out(self) -> None:
        starter = Player(
            "qb1", "Injured QB", Position.QB, (Position.QB,),
            10000, "BUF", "NE", "BUF@NE", status="OUT",
        )
        replacement = Player(
            "qb2", "Replacement QB", Position.QB, (Position.QB,),
            7000, "BUF", "NE", "BUF@NE",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME,
            (starter, replacement), "test",
        )
        projection = Projection(
            replacement.name, replacement.team, 14,
            platform_id=replacement.platform_id, floor=6, ceiling=22,
            bust_probability=.25, opportunity_stability=.8,
        )

        _, assessments = apply_opportunity_risk(
            slate, (projection,),
            (
                PlayerContext("qb1", 1, "OUT", None, False),
                PlayerContext("qb2", 2, None, None, True),
            ),
        )

        self.assertNotIn(assessments[0].tier, {"Watch", "Fragile"})
        self.assertNotIn("QB2", " ".join(assessments[0].reasons))

    def test_one_game_sample_cannot_look_like_a_strong_safe_role(self) -> None:
        player = Player(
            "rb2", "Small Sample Back", Position.RB,
            (Position.RB, Position.FLEX), 3000, "GB", "DAL", "DAL@GB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 2.6, platform_id=player.platform_id,
            floor=2.6, ceiling=2.6, p10=2.6, p25=2.6, p75=2.6, p90=2.6,
            bust_probability=0, sample_size=1,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext("rb2", 2, None, None, True),),
        )

        self.assertEqual(assessments[0].tier, "Watch")
        self.assertIn("one-game sample", " ".join(assessments[0].reasons))
        self.assertNotIn("low modeled bust", " ".join(assessments[0].reasons))
        self.assertGreaterEqual(adjusted[0].bust_probability, .45)

    def test_unconfirmed_injury_return_widens_downside(self) -> None:
        player = Player(
            "wr1", "Returning Receiver", Position.WR,
            (Position.WR, Position.FLEX), 8000, "NE", "CHI", "NE@CHI",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 15, platform_id=player.platform_id,
            floor=8, ceiling=28, p10=5, p25=9, p75=19, p90=29,
            bust_probability=.25, opportunity_stability=.8,
            recent_return_games=1,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext("wr1", 1, None, None, True),),
        )

        self.assertEqual(adjusted[0].projected_points, 15)
        self.assertEqual(adjusted[0].bust_probability, .5)
        self.assertLess(adjusted[0].floor, projection.floor)
        self.assertIn("multi-game absence", " ".join(assessments[0].reasons))

    def test_confirmed_normal_role_suppresses_return_penalty(self) -> None:
        player = Player(
            "wr1", "Returning Receiver", Position.WR,
            (Position.WR, Position.FLEX), 8000, "NE", "CHI", "NE@CHI",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 15, platform_id=player.platform_id,
            floor=8, ceiling=28, bust_probability=.25,
            opportunity_stability=.8, recent_return_games=1,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext(
                "wr1", 1, None, None, True, expected_role="normal"
            ),),
        )

        self.assertEqual(adjusted[0].bust_probability, .25)
        self.assertNotIn("multi-game absence", " ".join(assessments[0].reasons))

    def test_limited_practice_without_props_marks_workload_uncertain(self) -> None:
        player = Player(
            "rb1", "Returning starter", Position.RB,
            (Position.RB, Position.FLEX), 7000, "MIN", "GB", "MIN@GB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 18, platform_id=player.platform_id,
            floor=11, ceiling=25, bust_probability=.15,
            opportunity_stability=.85, prop_market_count=0,
            prop_coverage_checked=True,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext("rb1", 1, None, "Limited Participation", True),),
        )

        self.assertGreaterEqual(adjusted[0].bust_probability, .45)
        self.assertIn("limited practice", " ".join(assessments[0].reasons))
        self.assertIn("no player props", " ".join(assessments[0].reasons))

    def test_depth_one_does_not_restore_sharply_declining_cfb_role(self) -> None:
        player = Player(
            "wr1", "Declining Starter", Position.WR,
            (Position.WR, Position.FLEX), 3900, "WVU", "UH", "UH@WVU",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 7.4, platform_id=player.platform_id,
            floor=2, ceiling=17.2, p10=.5, p25=2, p75=11.2, p90=17.2,
            bust_probability=.45, sample_size=7, opportunity_stability=0,
        )

        adjusted, assessments = apply_opportunity_risk(
            slate, (projection,),
            (PlayerContext("wr1", 1, None, None, True),),
        )

        self.assertEqual(assessments[0].tier, "Fragile")
        self.assertNotIn(
            "listed first", " ".join(assessments[0].reasons)
        )
        self.assertLess(adjusted[0].ceiling, projection.ceiling)


if __name__ == "__main__":
    unittest.main()
