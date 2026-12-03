from __future__ import annotations

import tempfile
import unittest
import zipfile
import io
from os import utime
from pathlib import Path
from time import time

from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Projection, Slate
from dfs_optimizer.services import (
    add_verified_active_projection_fallbacks,
    historical_data_coverage,
    historical_data_paths,
    nfl_historical_input_snapshot,
)
from dfs_optimizer.services.player_context import PlayerContext
from dfs_optimizer.services.projections import build_historical_projections, recent_nfl_receiver_targets


class HistoricalProjectionServiceTests(unittest.TestCase):
    def test_historical_dst_projection_uses_schedule_team_alias(self) -> None:
        player = Player(
            "jax-defense", "Jacksonville Jaguars", Position.DST, (Position.DST,),
            4700, "JAC", "TEN", "TEN@JAC",
        )
        slate = Slate(Platform.FANDUEL, ContestFormat.CLASSIC, (player,), "test.csv")
        with tempfile.TemporaryDirectory() as directory:
            paths = historical_data_paths(2026, directory)
            for path in (*paths.player_files, *paths.team_files, *paths.snap_files):
                path.write_text("season,week,team\n")
            paths.team_files[-1].write_text(
                "season,week,team,season_type,game_id,opponent_team,def_sacks\n"
                "2026,1,JAX,REG,game-1,TEN,3\n"
            )
            paths.games_file.write_text(
                "season,week,game_id,home_team,away_team,home_score,away_score\n"
                "2026,1,game-1,JAX,TEN,24,17\n"
            )
            (projection,) = build_historical_projections(slate, 2026, 2, directory)
        self.assertEqual((projection.platform_id, projection.team), ("jax-defense", "JAC"))
        self.assertEqual(projection.sample_size, 1)

    def test_recent_targets_use_prior_team_games_with_observed_workload(self) -> None:
        snapshot = io.BytesIO()
        with zipfile.ZipFile(snapshot, "w") as archive:
            archive.writestr("teams_2026.csv", "week,team\n1,BUF\n2,BUF\n3,BUF\n4,BUF\n2,NYJ\n")
            archive.writestr(
                "players_2026.csv",
                "week,team,position,player_display_name,targets\n"
                "1,BUF,WR,Other Player,2\n2,BUF,WR,Test Jr.,4\n"
                "3,BUF,WR,Other Player,1\n4,BUF,WR,Test Jr.,20\n"
                "2,NYJ,WR,Test Jr.,8\n",
            )
            archive.writestr(
                "snap_counts_2026.csv",
                "week,team,position,player,offense_snaps\n"
                "1,BUF,WR,Test Jr.,0\n3,BUF,WR,Test Jr.,15\n",
            )
        targets = recent_nfl_receiver_targets(snapshot.getvalue(), 2026, 4)
        self.assertEqual(targets[("testjr", "BUF")], (4, 0))
        self.assertNotIn(("testjr", "NYJ"), targets)

    def test_backfills_verified_active_player_missing_from_history(self) -> None:
        player = Player(
            "punt", "Low-sample tight end", Position.TE,
            (Position.TE, Position.FLEX), 200, "HOU", "IND", "IND@HOU",
            platform_average=.52,
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test.csv"
        )
        context = PlayerContext("punt", 4, None, None, True)

        result = add_verified_active_projection_fallbacks(slate, (), (context,))

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].projected_points, .52)
        self.assertEqual(result[0].floor, 0)
        self.assertGreaterEqual(result[0].p90, 4)
        self.assertEqual(result[0].confidence_tier, "Low")

    def test_does_not_backfill_unavailable_or_practice_squad_player(self) -> None:
        players = (
            Player("out", "Out player", Position.WR, (Position.WR,), 200,
                   "HOU", "IND", "IND@HOU", platform_average=3, status="OUT"),
            Player("ps", "Practice player", Position.WR, (Position.WR,), 200,
                   "HOU", "IND", "IND@HOU", platform_average=3),
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, players, "test.csv"
        )
        contexts = (
            PlayerContext("out", 2, "OUT", None, False),
            PlayerContext("ps", 99, "PRACTICE SQUAD", None, True,
                          role_note="Ourlads practice squad"),
        )

        self.assertEqual(
            add_verified_active_projection_fallbacks(slate, (), contexts), ()
        )

    def test_preserves_existing_historical_projection(self) -> None:
        player = Player(
            "known", "Known player", Position.WR, (Position.WR,), 5000,
            "HOU", "IND", "IND@HOU", platform_average=2,
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test.csv"
        )
        existing = Projection(player.name, player.team, 8, platform_id="known")

        result = add_verified_active_projection_fallbacks(
            slate, (existing,), (PlayerContext("known", 1, None, None, True),)
        )

        self.assertEqual(result, (existing,))

    def test_resolves_current_and_previous_season_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = historical_data_paths(2026, directory)

            self.assertEqual(
                paths.player_files,
                (
                    Path(directory) / "players_2025.csv",
                    Path(directory) / "players_2026.csv",
                ),
            )
            self.assertEqual(
                paths.team_files,
                (
                    Path(directory) / "teams_2025.csv",
                    Path(directory) / "teams_2026.csv",
                ),
            )
            self.assertEqual(
                paths.snap_files,
                (
                    Path(directory) / "snap_counts_2025.csv",
                    Path(directory) / "snap_counts_2026.csv",
                ),
            )
            self.assertEqual(paths.games_file, Path(directory) / "games.csv")
            self.assertEqual(len(paths.missing), 7)
            self.assertIsNone(paths.age_hours)

    def test_reports_age_from_oldest_historical_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = historical_data_paths(2026, directory)
            all_paths = (
                *paths.player_files, *paths.team_files, *paths.snap_files,
                paths.games_file,
            )
            for path in all_paths:
                path.write_text("test", encoding="utf-8")
            old_time = time() - 18 * 3600
            utime(paths.player_files[0], (old_time, old_time))

            self.assertGreaterEqual(paths.age_hours, 17.9)

    def test_reports_latest_current_season_stats_and_snap_weeks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = historical_data_paths(2026, directory)
            paths.player_files[1].write_text(
                "season,week,season_type\n2025,18,REG\n2026,4,REG\n2026,5,POST\n",
                encoding="utf-8",
            )
            paths.snap_files[1].write_text(
                "season,week,game_type\n2026,2,REG\n2026,3,REG\n",
                encoding="utf-8",
            )

            coverage = historical_data_coverage(paths, 2026)

            self.assertEqual(coverage.stats_week, 4)
            self.assertEqual(coverage.snap_week, 3)

    def test_snapshots_exact_historical_inputs_for_future_rebuilds(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            paths = historical_data_paths(2026, directory)
            all_paths = (
                *paths.player_files, *paths.team_files, *paths.snap_files,
                paths.games_file,
            )
            for index, path in enumerate(all_paths):
                path.write_text(f"source-{index}\n", encoding="utf-8")
            injuries = Path(directory) / "injuries_2026.csv"
            injuries.write_text("week,report_status\n1,Out\n", encoding="utf-8")

            content = nfl_historical_input_snapshot(2026, directory)

            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                self.assertEqual(
                    set(archive.namelist()), {path.name for path in (*all_paths, injuries)}
                )
                self.assertEqual(archive.read(injuries.name), injuries.read_bytes())
                self.assertEqual(
                    archive.read(paths.player_files[0].name), b"source-0\n"
                )

    def test_snapshot_requires_every_model_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                nfl_historical_input_snapshot(2026, directory)


if __name__ == "__main__":
    unittest.main()
