from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Slate
from dfs_optimizer.data_sources.nfl_news import NFLNewsCandidate
from dfs_optimizer.services.weekly_context import (
    apply_coach_signals_to_player_context,
    apply_inferred_news_signals_to_player_context,
    append_weekly_snapshot_history,
    build_weekly_context,
    import_coach_signals,
    infer_high_confidence_news_signals,
    infer_roster_competition_signals,
    load_practice_trajectories,
    supports_showdown_special_teams_scenario,
    TeamWeeklyContext,
    weekly_context_snapshot,
)
from dfs_optimizer.services.player_context import PlayerContext


class WeeklyContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.slate = Slate(
            Platform.DRAFTKINGS,
            ContestFormat.CLASSIC,
            (
                Player("a", "Away QB", Position.QB, (Position.QB,), 6000, "SEA", "MIA", "SEA@MIA"),
                Player("b", "Home WR", Position.WR, (Position.WR,), 6000, "MIA", "SEA", "SEA@MIA"),
            ),
            "salaries.csv",
        )

    def test_builds_rest_travel_weather_and_defensive_injury_context(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "games.csv").write_text(
                "season,week,away_team,home_team,away_rest,home_rest,roof,temp,wind,total_line\n"
                "2026,8,SEA,MIA,4,14,outdoors,84,18,45.5\n"
            )
            (root / "injuries_2026.csv").write_text(
                "season,week,team,position,full_name,report_status,practice_status\n"
                "2026,8,SEA,WR,Wide Receiver,Questionable,Limited Participation in Practice\n"
                "2026,8,MIA,CB,Top Corner,Out,Did Not Participate In Practice\n"
            )

            contexts = build_weekly_context(self.slate, 2026, 8, root)
            away = next(item for item in contexts if item.team == "SEA")

            self.assertTrue(away.short_week)
            self.assertGreater(away.travel_miles, 2000)
            self.assertEqual(away.game_total, 45.5)
            self.assertEqual(away.wind_mph, 18)
            self.assertEqual(dict(away.practice_counts)["LP"], 1)
            self.assertEqual(away.defensive_absences, ("Top Corner",))
            self.assertTrue(any("Wind watch" in note for note in away.notes))
            self.assertEqual(away.home_team, "MIA")

    def test_low_total_supports_special_teams_without_tnf_penalty(self) -> None:
        low_total = TeamWeeklyContext(
            "WAS", "NYG", "WAS@NYG", 4, True, False, 0, "outdoors",
            50, 10, (), (), (), game_total=43.5,
        )
        ordinary_tnf = TeamWeeklyContext(
            "WAS", "NYG", "WAS@NYG", 4, True, False, 0, "outdoors",
            50, 10, (), (), (), game_total=47.0,
        )

        self.assertTrue(supports_showdown_special_teams_scenario((low_total,)))
        self.assertFalse(supports_showdown_special_teams_scenario((ordinary_tnf,)))

    def test_adverse_weather_requires_short_week_for_special_teams(self) -> None:
        normal_rest = TeamWeeklyContext(
            "BUF", "MIA", "BUF@MIA", 7, False, False, 0, "outdoors",
            45, 18, (), (), (), game_total=47.0,
        )
        short_rest = replace(normal_rest, rest_days=4, short_week=True)

        self.assertFalse(supports_showdown_special_teams_scenario((normal_rest,)))
        self.assertTrue(supports_showdown_special_teams_scenario((short_rest,)))

    def test_snapshot_history_deduplicates_unchanged_facts(self) -> None:
        snapshot_one = weekly_context_snapshot(
            (), season=2026, week=8,
            checked_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        )
        snapshot_two = weekly_context_snapshot(
            (), season=2026, week=8,
            checked_at=datetime(2026, 10, 20, 4, tzinfo=timezone.utc),
        )
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "history.jsonl"
            self.assertTrue(append_weekly_snapshot_history(path, snapshot_one))
            self.assertFalse(append_weekly_snapshot_history(path, snapshot_two))
            self.assertEqual(len(path.read_text().splitlines()), 1)

            next_day = weekly_context_snapshot(
                (), season=2026, week=8,
                checked_at=datetime(2026, 10, 21, tzinfo=timezone.utc),
            )
            self.assertTrue(append_weekly_snapshot_history(path, next_day))
            self.assertEqual(len(path.read_text().splitlines()), 2)

    def test_imports_attributed_coach_signal(self) -> None:
        signals = import_coach_signals(
            b"player,team,signal,confidence,speaker,published_at,source_url,note\n"
            b"Player One,SEA,expanded,high,Head Coach,2026-10-27,https://example.com,More routes\n"
        )
        self.assertEqual(signals[0].signal, "expanded")
        self.assertEqual(signals[0].speaker, "Head Coach")

        payload = json.loads(weekly_context_snapshot(
            (), season=2026, week=8, coach_signals=signals
        ))
        self.assertEqual(payload["coach_signals"][0]["player"], "Player One")

    def test_loads_player_practice_movement(self) -> None:
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "history.jsonl"
            base = {
                "schema_version": 1, "season": 2026, "week": 8,
                "teams": [], "coach_signals": [],
                "player_observations": [{
                    "platform_id": "a", "name": "Away QB", "team": "SEA",
                    "injury_status": "QUESTIONABLE", "active": True,
                    "depth_chart_position": 1, "expected_role": None, "role_note": None,
                }],
            }
            first = dict(base, checked_at_utc="2026-10-20T12:00:00+00:00")
            first["player_observations"] = [dict(base["player_observations"][0], practice_participation="Did Not Participate In Practice")]
            second = dict(base, checked_at_utc="2026-10-21T12:00:00+00:00")
            second["player_observations"] = [dict(base["player_observations"][0], practice_participation="Full Participation in Practice")]
            path.write_text(json.dumps(first) + "\n" + json.dumps(second) + "\n")

            trajectory = load_practice_trajectories(path)[0]

            self.assertEqual(trajectory.observations, ("Tue DNP", "Wed FP"))
            self.assertTrue(trajectory.improving)

    def test_confirmed_coach_signal_updates_optimizer_role_context(self) -> None:
        signals = import_coach_signals(
            b"player,team,signal,confidence,speaker,published_at,source_url,note\n"
            b"Away QB,SEA,limited,high,Head Coach,2026-10-27,https://example.com,Snap count\n"
        )
        contexts = apply_coach_signals_to_player_context(
            self.slate,
            (PlayerContext("a", 1, None, "FP", True),),
            signals,
        )

        self.assertEqual(contexts[0].expected_role, "limited")
        self.assertIn("Head Coach", contexts[0].role_note)
        self.assertIn("https://example.com", contexts[0].role_note)

    def test_explicit_first_party_news_is_applied_automatically(self) -> None:
        candidate = NFLNewsCandidate(
            team="SEA",
            title="Coach says Away QB will start with no limitations",
            source="Seattle Seahawks",
            url="https://www.seahawks.com/news/report",
            published_at="2026-10-27T14:00:00+00:00",
            matched_players=("Away QB",),
            topics=("role", "coach"),
        )

        signals = infer_high_confidence_news_signals((candidate,))
        contexts = apply_inferred_news_signals_to_player_context(
            self.slate,
            (PlayerContext("a", 1, None, "FP", True),),
            signals,
        )

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].signal, "normal")
        self.assertEqual(contexts[0].expected_role, "normal")
        self.assertIn("Automatic first-party news signal", contexts[0].role_note)

    def test_trusted_college_team_source_can_create_role_signal(self) -> None:
        candidate = NFLNewsCandidate(
            team="MICH",
            title="Coach says Donovan Edwards will start with no limitations",
            source="Michigan Athletics",
            url="https://mgoblue.com/news/role",
            published_at="2026-11-14T09:00:00-05:00",
            matched_players=("Donovan Edwards",),
            topics=("role", "coach"),
            trusted_source=True,
        )

        signals = infer_high_confidence_news_signals((candidate,))

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].signal, "normal")

    def test_ambiguous_or_third_party_news_remains_review_only(self) -> None:
        ambiguous = NFLNewsCandidate(
            "SEA", "Away QB could have a good game", "Seattle Seahawks",
            "https://www.seahawks.com/news/preview", None, ("Away QB",), ("role",),
        )
        third_party = NFLNewsCandidate(
            "SEA", "Away QB will start with no limitations", "Example News",
            "https://example.com/report", None, ("Away QB",), ("role",),
        )

        self.assertEqual(
            infer_high_confidence_news_signals((ambiguous, third_party)), ()
        )

    def test_recent_acquisition_creates_bounded_incumbent_competition_signal(self) -> None:
        slate = Slate(
            Platform.DRAFTKINGS,
            ContestFormat.CLASSIC,
            (
                Player("new", "New Receiver", Position.WR, (Position.WR,),
                       4700, "SEA", "MIA", "SEA@MIA"),
                Player("inc", "Incumbent Receiver", Position.WR, (Position.WR,),
                       4400, "SEA", "MIA", "SEA@MIA"),
                Player("star", "Star Receiver", Position.WR, (Position.WR,),
                       9000, "SEA", "MIA", "SEA@MIA"),
            ),
            "salaries.csv",
        )
        candidate = NFLNewsCandidate(
            team="SEA",
            title="What will New Receiver's workload be in his Seahawks debut?",
            source="Sports Illustrated",
            url="https://example.com/new-receiver",
            published_at="2026-11-15T10:00:00+00:00",
            matched_players=("New Receiver",),
            topics=("role",),
        )

        signals = infer_roster_competition_signals(
            slate,
            (candidate,),
            (
                PlayerContext("new", 1, None, None, True),
                PlayerContext("inc", 1, None, None, True),
                PlayerContext("star", 1, None, None, True),
            ),
        )

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].player, "Incumbent Receiver")
        self.assertEqual(signals[0].signal, "competition")

    def test_trade_rumor_headline_does_not_create_competition_signal(self) -> None:
        slate = Slate(
            Platform.DRAFTKINGS,
            ContestFormat.CLASSIC,
            (
                Player("one", "Featured Back", Position.RB, (Position.RB,),
                       6500, "SEA", "MIA", "SEA@MIA"),
                Player("two", "Reserve Back", Position.RB, (Position.RB,),
                       4500, "SEA", "MIA", "SEA@MIA"),
            ),
            "salaries.csv",
        )
        candidate = NFLNewsCandidate(
            team="SEA",
            title="A trade pitch that could reshape the Seahawks backfield",
            source="Sports Illustrated",
            url="https://example.com/trade-pitch",
            published_at="2026-11-15T10:00:00+00:00",
            matched_players=("Reserve Back",),
            topics=("role",),
        )

        signals = infer_roster_competition_signals(slate, (candidate,))

        self.assertEqual(signals, ())

    def test_manual_role_report_overrides_automatic_news(self) -> None:
        manual = PlayerContext(
            "a", 1, None, "FP", True,
            expected_role="limited", role_note="Personally confirmed snap count",
        )
        automatic = import_coach_signals(
            b"player,team,signal,confidence,speaker,published_at,source_url,note\n"
            b"Away QB,SEA,normal,high,,2026-10-27,https://seahawks.com,Automatic first-party news signal: full-go\n"
        )

        manual = replace(manual, expected_role="limited", role_note="Personally confirmed snap count")
        contexts = apply_inferred_news_signals_to_player_context(
            self.slate, (manual,), automatic
        )

        self.assertEqual(contexts[0].expected_role, "limited")
        self.assertEqual(contexts[0].role_note, "Personally confirmed snap count")


if __name__ == "__main__":
    unittest.main()
