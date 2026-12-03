from __future__ import annotations

from datetime import datetime, timezone
import unittest

from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Projection, Slate
from dfs_optimizer.services.weekly_adjustments import apply_weekly_projection_context
from dfs_optimizer.services.weekly_context import TeamWeeklyContext


class WeeklyAdjustmentTests(unittest.TestCase):
    def test_live_high_wind_boundedly_scales_pass_game_distribution(self) -> None:
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC,
            (Player("qb", "Quarterback", Position.QB, (Position.QB,), 7000, "SEA", "SF", "SEA@SF"),),
            "salary.csv",
        )
        projection = Projection(
            "Quarterback", "SEA", 20, "qb", floor=10, ceiling=35,
            p10=8, p25=14, p75=27, p90=32, bust_probability=.25,
        )
        weekly = TeamWeeklyContext(
            "SEA", "SF", "SEA@SF", 7, False, False, 700, "outdoors",
            45, 22, (), (), (), home_team="SF",
            kickoff_utc=datetime(2026, 10, 27, tzinfo=timezone.utc),
            precipitation_probability=20, weather_summary="Windy",
            weather_source="National Weather Service",
        )

        projections, adjustments = apply_weekly_projection_context(
            slate, (projection,), (weekly,)
        )

        self.assertAlmostEqual(projections[0].projected_points, 19)
        self.assertAlmostEqual(projections[0].p90, 30.4)
        self.assertAlmostEqual(projections[0].bust_probability, .30)
        self.assertEqual(adjustments[0].factor, .95)
        self.assertIn("live kickoff wind 22 mph", projections[0].confidence_reasons)

    def test_cached_weather_does_not_apply_second_adjustment(self) -> None:
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC,
            (Player("wr", "Receiver", Position.WR, (Position.WR,), 6000, "SEA", "SF", "SEA@SF"),),
            "salary.csv",
        )
        projection = Projection("Receiver", "SEA", 15, "wr")
        weekly = TeamWeeklyContext(
            "SEA", "SF", "SEA@SF", 7, False, False, 700, "outdoors",
            45, 25, (), (), (),
        )

        projections, adjustments = apply_weekly_projection_context(
            slate, (projection,), (weekly,)
        )

        self.assertEqual(projections[0].projected_points, 15)
        self.assertEqual(adjustments, ())

    def test_outdoor_precipitation_and_cold_compound_boundedly(self) -> None:
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC,
            (Player("wr", "Receiver", Position.WR, (Position.WR,), 6000,
                    "SEA", "SF", "SEA@SF"),),
            "salary.csv",
        )
        projection = Projection(
            "Receiver", "SEA", 20, "wr", floor=10, ceiling=30,
            p10=7, p25=12, p75=25, p90=29, bust_probability=.2,
        )
        weekly = TeamWeeklyContext(
            "SEA", "SF", "SEA@SF", 7, False, False, 700, "outdoors",
            22, 10, (), (), (), precipitation_probability=80,
            weather_summary="Rain and snow showers",
            weather_source="National Weather Service",
        )

        projections, adjustments = apply_weekly_projection_context(
            slate, (projection,), (weekly,)
        )

        self.assertAlmostEqual(adjustments[0].factor, .9604)
        self.assertAlmostEqual(projections[0].projected_points, 19.208)
        self.assertIn("Rain and snow showers", adjustments[0].reasons)
        self.assertIn("kickoff temperature 22°F", adjustments[0].reasons)

    def test_indoor_game_ignores_outdoor_station_weather(self) -> None:
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC,
            (Player("qb", "Quarterback", Position.QB, (Position.QB,), 7000,
                    "MIN", "DET", "MIN@DET"),),
            "salary.csv",
        )
        projection = Projection("Quarterback", "MIN", 20, "qb")
        weekly = TeamWeeklyContext(
            "MIN", "DET", "MIN@DET", 7, False, False, 500, "dome",
            18, 28, (), (), (), precipitation_probability=90,
            weather_summary="Heavy snow",
            weather_source="National Weather Service",
        )

        projections, adjustments = apply_weekly_projection_context(
            slate, (projection,), (weekly,)
        )

        self.assertEqual(projections, (projection,))
        self.assertEqual(adjustments, ())


if __name__ == "__main__":
    unittest.main()
