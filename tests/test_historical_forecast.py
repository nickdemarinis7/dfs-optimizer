from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Slate
from dfs_optimizer.projections import forecast_from_nflverse
from dfs_optimizer.projections.historical import (
    _normalize,
    _role_trend_factor,
    _combine_role_trends,
    _snap_role_trend_factor,
    _team_opportunity_totals,
    _team_share_role_trend_factor,
)


class HistoricalForecastTests(unittest.TestCase):
    def test_name_normalization_ignores_generational_suffixes(self) -> None:
        self.assertEqual(_normalize("James Cook III"), _normalize("James Cook"))
        self.assertEqual(_normalize("Anthony Richardson Sr."), _normalize("Anthony Richardson"))

    def test_matches_known_salary_name_alias_to_historical_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            players = root / "players.csv"
            teams = root / "teams.csv"
            games = root / "games.csv"
            players.write_text(
                "season,week,season_type,player_display_name,position,targets,receptions,receiving_yards\n"
                "2026,1,REG,Marquise Brown,WR,6,4,60\n",
                encoding="utf-8",
            )
            teams.write_text(
                "season,week,season_type,game_id,team\n2026,1,REG,g1,KC\n",
                encoding="utf-8",
            )
            games.write_text(
                "game_id,home_team,away_team,home_score,away_score\n",
                encoding="utf-8",
            )
            slate = Slate(
                Platform.DRAFTKINGS,
                ContestFormat.SINGLE_GAME,
                (Player(
                    "wr", "Hollywood Brown", Position.WR,
                    (Position.WR, Position.FLEX), 5000, "KC", "DEN", "KC@DEN",
                ),),
                "test.csv",
            )

            offense, _ = forecast_from_nflverse(
                slate, (players,), (teams,), games, 2026, 2
            )

            self.assertEqual(len(offense), 1)
            self.assertEqual(offense[0].name, "Hollywood Brown")

    def test_weights_recent_games_and_excludes_target_week(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            players = root / "players.csv"
            teams = root / "teams.csv"
            games = root / "games.csv"
            players.write_text(
                "season,week,season_type,player_display_name,position,attempts,passing_yards,passing_tds,passing_interceptions\n"
                "2026,2,REG,Test Quarterback,QB,30,200,1,0\n"
                "2026,3,REG,Test Quarterback,QB,40,300,2,0\n"
                "2026,4,REG,Test Quarterback,QB,60,999,9,0\n",
                encoding="utf-8",
            )
            teams.write_text(
                "season,week,season_type,game_id,team,def_sacks,def_interceptions\n"
                "2026,2,REG,g2,AAA,2,1\n"
                "2026,3,REG,g3,AAA,4,0\n"
                "2026,4,REG,g4,AAA,20,10\n",
                encoding="utf-8",
            )
            games.write_text(
                "game_id,home_team,away_team,home_score,away_score\n"
                "g2,AAA,BBB,20,10\n"
                "g3,AAA,BBB,24,14\n"
                "g4,AAA,BBB,50,0\n",
                encoding="utf-8",
            )
            slate = Slate(
                Platform.DRAFTKINGS,
                ContestFormat.CLASSIC,
                (
                    Player("qb", "Test Quarterback", Position.QB, (Position.QB,), 5000, "AAA", "BBB", "AAA@BBB"),
                    Player("dst", "Test Defense", Position.DST, (Position.DST,), 3000, "AAA", "BBB", "AAA@BBB"),
                ),
                "test.csv",
            )

            offense, defense = forecast_from_nflverse(
                slate, (players,), (teams,), games, 2026, 4
            )

            self.assertAlmostEqual(sum(defense[0].stats.points_allowed_probabilities), 1)
            self.assertGreater(offense[0].stats.passing_yards, 200)
            self.assertLess(offense[0].stats.passing_yards, 300)

    def test_suppresses_stale_starter_projection_for_current_backup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            players = root / "players.csv"
            teams = root / "teams.csv"
            games = root / "games.csv"
            players.write_text(
                "season,week,season_type,player_display_name,position,carries,targets,rushing_yards\n"
                "2025,18,REG,Backup Runner,RB,18,4,90\n"
                "2026,1,REG,Backup Runner,RB,1,0,3\n"
                "2026,3,REG,Backup Runner,RB,1,0,2\n",
                encoding="utf-8",
            )
            teams.write_text(
                "season,week,season_type,game_id,team\n"
                "2026,1,REG,g1,AAA\n"
                "2026,2,REG,g2,AAA\n"
                "2026,3,REG,g3,AAA\n",
                encoding="utf-8",
            )
            games.write_text(
                "game_id,home_team,away_team,home_score,away_score\n",
                encoding="utf-8",
            )
            slate = Slate(
                Platform.DRAFTKINGS,
                ContestFormat.CLASSIC,
                (Player(
                    "rb", "Backup Runner", Position.RB, (Position.RB,), 3000,
                    "AAA", "BBB", "AAA@BBB", platform_average=1.0,
                ),),
                "test.csv",
            )

            offense, _ = forecast_from_nflverse(
                slate, (players,), (teams,), games, 2026, 4
            )

            self.assertEqual(offense, ())

    def test_keeps_low_average_player_with_recent_role_growth(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            players = root / "players.csv"
            teams = root / "teams.csv"
            games = root / "games.csv"
            players.write_text(
                "season,week,season_type,player_display_name,position,carries,targets,receiving_yards\n"
                "2026,1,REG,Growing Tight End,TE,0,0,0\n"
                "2026,2,REG,Growing Tight End,TE,0,1,5\n"
                "2026,3,REG,Growing Tight End,TE,0,1,6\n"
                "2026,4,REG,Growing Tight End,TE,0,2,14\n"
                "2026,5,REG,Growing Tight End,TE,0,5,35\n",
                encoding="utf-8",
            )
            teams.write_text(
                "season,week,season_type,game_id,team\n"
                "2026,1,REG,g1,AAA\n"
                "2026,2,REG,g2,AAA\n"
                "2026,3,REG,g3,AAA\n"
                "2026,4,REG,g4,AAA\n"
                "2026,5,REG,g5,AAA\n",
                encoding="utf-8",
            )
            games.write_text(
                "game_id,home_team,away_team,home_score,away_score\n",
                encoding="utf-8",
            )
            slate = Slate(
                Platform.FANDUEL,
                ContestFormat.SINGLE_GAME,
                (Player(
                    "te", "Growing Tight End", Position.TE, (Position.FLEX,),
                    2_600, "AAA", "BBB", "AAA@BBB", platform_average=1.7,
                    multiplier_salary=3_900,
                ),),
                "test.csv",
            )

            offense, _ = forecast_from_nflverse(
                slate, (players,), (teams,), games, 2026, 6
            )

            self.assertEqual(len(offense), 1)
            self.assertGreater(offense[0].stats.receiving_yards, 0)

    def test_role_trend_detects_reduced_role_and_ignores_absence_only_samples(self) -> None:
        declining = [
            {"carries": "7", "targets": "3"},
            {"carries": "6", "targets": "2"},
            {"carries": "18", "targets": "6"},
        ]
        injury_absence = [{}, {}, {"carries": "0", "targets": "9"}]

        self.assertAlmostEqual(_role_trend_factor(Position.RB, declining), 0.375)
        self.assertEqual(_role_trend_factor(Position.WR, injury_absence), 1.0)

    def test_team_share_detects_role_loss_hidden_by_stable_raw_targets(self) -> None:
        rows = [
            {"season": "2026", "week": "4", "team": "AAA", "position": "WR", "targets": "6", "target_share": ".15"},
            {"season": "2026", "week": "3", "team": "AAA", "position": "WR", "targets": "6", "target_share": ".15"},
            {"season": "2026", "week": "2", "team": "AAA", "position": "WR", "targets": "6", "target_share": ".30"},
            {"season": "2026", "week": "1", "team": "AAA", "position": "WR", "targets": "6", "target_share": ".30"},
        ]

        factor = _team_share_role_trend_factor(
            Position.WR,
            rows,
            _team_opportunity_totals(rows),
            "AAA",
        )

        self.assertAlmostEqual(factor, .50)

    def test_team_share_does_not_penalize_stable_role_in_slower_games(self) -> None:
        # Raw targets fell from eight to four, but the receiver retained the
        # same 25% share of a lower-volume offense.
        current_games = [
            {"season": "2026", "week": "4", "team": "AAA", "targets": "4", "target_share": ".25"},
            {"season": "2026", "week": "3", "team": "AAA", "targets": "4", "target_share": ".25"},
            {"season": "2026", "week": "2", "team": "AAA", "targets": "8", "target_share": ".25"},
            {"season": "2026", "week": "1", "team": "AAA", "targets": "8", "target_share": ".25"},
        ]

        factor = _team_share_role_trend_factor(
            Position.WR, current_games, {}, "AAA"
        )

        self.assertEqual(factor, 1.0)

    def test_running_back_share_combines_carries_and_targets(self) -> None:
        rows = []
        for week, lead_carries, lead_targets in (
            (1, 10, 2), (2, 10, 2), (3, 18, 4), (4, 18, 4)
        ):
            rows.extend((
                {"season": "2026", "week": str(week), "team": "AAA", "position": "RB", "carries": str(lead_carries), "targets": str(lead_targets)},
                {"season": "2026", "week": str(week), "team": "AAA", "position": "RB", "carries": str(24 - lead_carries), "targets": str(6 - lead_targets)},
            ))
        lead_games = [rows[index] for index in (6, 4, 2, 0)]

        factor = _team_share_role_trend_factor(
            Position.RB,
            lead_games,
            _team_opportunity_totals(rows),
            "AAA",
        )

        self.assertEqual(factor, 1.15)

    def test_missed_games_with_no_snaps_do_not_crush_returning_qb_forecast(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            players = root / "players.csv"
            teams = root / "teams.csv"
            snaps = root / "snaps.csv"
            games = root / "games.csv"
            players.write_text(
                "season,week,season_type,player_display_name,position,attempts,passing_yards,passing_tds,passing_interceptions\n"
                "2026,1,REG,Returning Quarterback,QB,30,240,2,0\n"
                "2026,4,REG,Returning Quarterback,QB,30,240,2,0\n",
                encoding="utf-8",
            )
            teams.write_text(
                "season,week,season_type,game_id,team\n"
                "2026,1,REG,g1,AAA\n"
                "2026,2,REG,g2,AAA\n"
                "2026,3,REG,g3,AAA\n"
                "2026,4,REG,g4,AAA\n",
                encoding="utf-8",
            )
            snaps.write_text(
                "season,week,game_type,player,team,offense_pct\n"
                "2026,1,REG,Returning Quarterback,AAA,1.0\n"
                "2026,4,REG,Returning Quarterback,AAA,1.0\n",
                encoding="utf-8",
            )
            games.write_text(
                "game_id,home_team,away_team,home_score,away_score\n",
                encoding="utf-8",
            )
            slate = Slate(
                Platform.DRAFTKINGS,
                ContestFormat.SINGLE_GAME,
                (Player(
                    "qb", "Returning Quarterback", Position.QB, (Position.QB,),
                    10_000, "AAA", "BBB", "AAA@BBB", multiplier_salary=15_000,
                ),),
                "test.csv",
            )

            offense, _ = forecast_from_nflverse(
                slate,
                (players,),
                (teams,),
                games,
                2026,
                5,
                snap_files=(snaps,),
            )

            self.assertEqual(len(offense), 1)
            self.assertGreater(offense[0].stats.passing_yards, 200)
            no_snap_feed, _ = forecast_from_nflverse(slate, (players,), (teams,), games, 2026, 5)
            self.assertEqual(no_snap_feed, offense)

            with snaps.open("a", encoding="utf-8") as handle:
                handle.write("2026,3,REG,Returning Quarterback,AAA,0.0\n")
            zero_snap_row, _ = forecast_from_nflverse(
                slate, (players,), (teams,), games, 2026, 5, snap_files=(snaps,),
            )
            self.assertEqual(zero_snap_row, offense)

            with snaps.open("a", encoding="utf-8") as handle:
                handle.write("2026,2,REG,Returning Quarterback,AAA,0.5\n")
            played_without_stats, _ = forecast_from_nflverse(
                slate, (players,), (teams,), games, 2026, 5, snap_files=(snaps,),
            )
            self.assertLess(played_without_stats[0].stats.passing_yards, offense[0].stats.passing_yards)

    def test_mayer_style_spot_starts_do_not_survive_role_loss(self) -> None:
        current_games = [
            {"targets": "1"},
            {"targets": "1"},
            {"targets": "3"},
            {"targets": "4"},
            {"targets": "7"},
        ]

        self.assertLessEqual(
            _role_trend_factor(Position.TE, current_games),
            0.25,
        )

    def test_snap_share_confirms_role_loss_but_not_injury_absence(self) -> None:
        role_loss = [
            {"offense_pct": ".18"},
            {"offense_pct": ".22"},
            {"offense_pct": ".75"},
            {"offense_pct": ".81"},
            {"offense_pct": ".78"},
        ]
        injury_absence = [{}, {}, {"offense_pct": ".80"}]

        self.assertLess(_snap_role_trend_factor(role_loss), .30)
        self.assertEqual(_snap_role_trend_factor(injury_absence), 1.0)

    def test_severe_receiver_cut_needs_matching_snap_evidence_to_soften(self):
        games = [{"season": "2026", "week": str(week)} for week in (11, 10, 9)]
        steady = [dict(game, offense_pct=share) for game, share in zip(
            games, ("0.79", "0.66", "0.80")
        )]
        self.assertEqual(_combine_role_trends(Position.WR, .53, .90, games, steady), .75)
        self.assertEqual(_combine_role_trends(Position.WR, .53, .45, games, steady), .45)
        self.assertEqual(_combine_role_trends(Position.WR, .53, 1, games, steady[1:]), .53)
        self.assertEqual(_combine_role_trends(Position.RB, .53, .90, games, steady), .53)


if __name__ == "__main__":
    unittest.main()
