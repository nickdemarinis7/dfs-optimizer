from __future__ import annotations

import unittest

import unittest

from dfs_optimizer.data_sources.cfb_game_context import parse_cfb_game_context
from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Projection, Slate, Sport
from dfs_optimizer.services.cfb_weekly_context import apply_cfb_weekly_context


class CFBGameContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = {"events": [{"competitions": [{
            "competitors": [
                {"homeAway": "home", "team": {"abbreviation": "AAA"}},
                {"homeAway": "away", "team": {"abbreviation": "BBB"}},
            ],
            "venue": {"fullName": "Example Stadium", "indoor": False},
            "weather": {
                "temperature": 22,
                "displayValue": "Snow showers",
                "wind": {"speed": "21 mph"},
            },
        }]}]}

    def test_parses_slate_weather_and_venue(self) -> None:
        contexts = parse_cfb_game_context(
            self.payload, frozenset({"AAA", "BBB"})
        )

        self.assertEqual(len(contexts), 2)
        home = next(item for item in contexts if item.team == "AAA")
        self.assertEqual(home.opponent, "BBB")
        self.assertEqual(home.temperature_f, 22)
        self.assertEqual(home.wind_mph, 21)
        self.assertEqual(home.venue, "Example Stadium")

    def test_applies_bounded_weather_penalty_to_cfb_pass_game(self) -> None:
        contexts = parse_cfb_game_context(
            self.payload, frozenset({"AAA", "BBB"})
        )
        player = Player(
            "qb", "Quarterback", Position.QB, (Position.QB,), 8000,
            "AAA", "BBB", "AAA@BBB 11/14/2026 12:00PM ET",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,),
            "DKSalaries.csv", Sport.CFB,
        )
        projection = Projection(
            "Quarterback", "AAA", 20, platform_id="qb", floor=10,
            ceiling=30, p90=30,
        )

        adjusted, audit = apply_cfb_weekly_context(
            slate, (projection,), contexts
        )

        self.assertAlmostEqual(adjusted[0].projected_points, 18.4)
        self.assertEqual(audit[0].factor, .92)
        self.assertIn("outdoor wind 21 mph", audit[0].reasons)


if __name__ == "__main__":
    unittest.main()
