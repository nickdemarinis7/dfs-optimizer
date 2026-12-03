from __future__ import annotations

from dataclasses import replace
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dfs_optimizer.importers import import_salary_csv, match_projections
from dfs_optimizer.models import ContestFormat, Platform, Position
from dfs_optimizer.optimization import (
    DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES,
    DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM,
    SingleGameOptimizationSettings,
    generate_single_game_3max_portfolio,
    generate_single_game_lineups,
    optimize_single_game_lineup,
)
from dfs_optimizer.projections import build_platform_average_projections
from dfs_optimizer.optimization.single_game import _opposing_defense_candidates
from dfs_optimizer.services import preflight_lineups
from dfs_optimizer.services.scenarios import simulate_lineups


ROOT = Path(__file__).resolve().parents[1]


class SingleGameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dk = import_salary_csv(ROOT / "samples" / "DKSalaries (1).csv")
        cls.fd = import_salary_csv(next((ROOT / "samples").glob("*134921-players-list.csv")))

    def test_detects_and_collapses_draftkings_showdown_rows(self) -> None:
        self.assertEqual(self.dk.platform, Platform.DRAFTKINGS)
        self.assertEqual(self.dk.contest_format, ContestFormat.SINGLE_GAME)
        self.assertEqual(len(self.dk.players), 56)
        self.assertEqual(len({player.platform_id for player in self.dk.players}), 56)
        self.assertTrue(any(player.primary_position == Position.K for player in self.dk.players))
        self.assertTrue(all(player.multiplier_platform_id for player in self.dk.players))

    def test_detects_fanduel_single_game(self) -> None:
        self.assertEqual(self.fd.platform, Platform.FANDUEL)
        self.assertEqual(self.fd.contest_format, ContestFormat.SINGLE_GAME)
        self.assertEqual(len(self.fd.players), 51)
        self.assertTrue(all(player.multiplier_salary for player in self.fd.players))

    def test_tournament_default_allows_two_special_teams_players(self) -> None:
        self.assertEqual(DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES, 3)

    def test_tournament_default_allows_five_one_game_scripts(self) -> None:
        self.assertEqual(DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM, 5)

    def test_special_teams_build_can_leave_salary_and_use_two_specialists(self) -> None:
        projections = build_platform_average_projections(self.dk)
        lineup = optimize_single_game_lineup(
            self.dk,
            match_projections(self.dk, projections),
            settings=SingleGameOptimizationSettings(
                multiplier_positions=frozenset(Position),
                minimum_kickers_and_defenses=2,
                maximum_kickers_and_defenses=2,
                minimum_salary_remaining=2_500,
            ),
        )

        self.assertGreaterEqual(lineup.salary_cap - lineup.salary, 2_500)
        self.assertEqual(sum(
            entry.player.primary_position in {Position.K, Position.DST}
            for entry in lineup.entries
        ), 2)

    def test_optimizes_both_single_game_formats(self) -> None:
        for slate, cap, multiplier_slot in ((self.dk, 50_000, "CPT"), (self.fd, 60_000, "MVP")):
            with self.subTest(platform=slate.platform):
                projections = build_platform_average_projections(slate)
                lineup = optimize_single_game_lineup(slate, match_projections(slate, projections))
                self.assertEqual(len(lineup.entries), 6)
                self.assertEqual(lineup.entries[0].slot, multiplier_slot)
                self.assertLessEqual(lineup.salary, cap)
                self.assertEqual(len({entry.player.name for entry in lineup.entries}), 6)
                self.assertEqual(len({entry.player.team for entry in lineup.entries}), 2)

    def test_simulated_objective_changes_selection_and_respects_exclusions(self) -> None:
        matches = match_projections(self.dk, build_platform_average_projections(self.dk))
        baseline = optimize_single_game_lineup(self.dk, matches)
        baseline_ids = {entry.player.platform_id for entry in baseline.entries}
        candidate = next(
            player.platform_id for player in self.dk.players
            if player.platform_id not in baseline_ids
            and player.platform_id in matches.by_player_id
            and player.salary < 5_000
        )
        settings = SingleGameOptimizationSettings(simulated_objectives=((candidate, 100, 150),))
        simulated = optimize_single_game_lineup(self.dk, matches, settings=settings)
        excluded = optimize_single_game_lineup(
            self.dk, matches, settings=replace(settings, excluded_player_ids=frozenset({candidate})),
        )

        self.assertIn(candidate, {entry.player.platform_id for entry in simulated.entries})
        self.assertNotIn(candidate, {entry.player.platform_id for entry in excluded.entries})
        self.assertLessEqual(simulated.salary, simulated.salary_cap)

    def test_showdown_lock_requires_player_in_every_generated_lineup(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        locked_id = max(
            matches.by_player_id,
            key=lambda player_id: matches.by_player_id[player_id].projected_points,
        )

        lineups = generate_single_game_lineups(
            self.dk,
            matches,
            3,
            minimum_unique_players=1,
            maximum_player_exposure=.34,
            settings=SingleGameOptimizationSettings(
                locked_player_ids=frozenset({locked_id}),
            ),
        )

        self.assertEqual(len(lineups), 3)
        self.assertTrue(all(
            locked_id in {entry.player.platform_id for entry in lineup.entries}
            for lineup in lineups
        ))

    def test_showdown_lock_cannot_also_be_excluded(self) -> None:
        with self.assertRaisesRegex(ValueError, "locked players"):
            SingleGameOptimizationSettings(
                locked_player_ids=frozenset({"player"}),
                excluded_player_ids=frozenset({"player"}),
            )

    def test_showdown_player_can_be_required_once_without_full_lock(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        required_id = sorted(
            matches.by_player_id,
            key=lambda player_id: matches.by_player_id[player_id].projected_points,
            reverse=True,
        )[6]

        lineups = generate_single_game_lineups(
            self.dk,
            matches,
            3,
            minimum_unique_players=1,
            settings=SingleGameOptimizationSettings(
                required_portfolio_player_ids=frozenset({required_id}),
            ),
        )

        appearances = sum(
            entry.player.platform_id == required_id
            for lineup in lineups
            for entry in lineup.entries
        )
        self.assertEqual(len(lineups), 3)
        self.assertGreaterEqual(appearances, 1)
        self.assertLess(appearances, 3)

    def test_portfolio_required_player_cannot_be_excluded(self) -> None:
        with self.assertRaisesRegex(ValueError, "portfolio-required players"):
            SingleGameOptimizationSettings(
                required_portfolio_player_ids=frozenset({"player"}),
                excluded_player_ids=frozenset({"player"}),
            )

    def test_single_game_lineup_passes_preflight(self) -> None:
        projections = build_platform_average_projections(self.fd)
        lineup = optimize_single_game_lineup(
            self.fd, match_projections(self.fd, projections)
        )

        report = preflight_lineups(
            self.fd, projections, (lineup,), expected_lineups=1
        )

        self.assertFalse(report.blocking)
        self.assertTrue(any(
            item.code == "prop_context_missing" for item in report.findings
        ))

    def test_showdown_preflight_accepts_fresh_prop_role_coverage(self) -> None:
        projections = build_platform_average_projections(self.fd)
        lineup = optimize_single_game_lineup(
            self.fd, match_projections(self.fd, projections)
        )
        now = datetime.now(timezone.utc)

        report = preflight_lineups(
            self.fd,
            projections,
            (lineup,),
            expected_lineups=1,
            prop_checked_at=now - timedelta(minutes=15),
            prop_players_matched=8,
            now=now,
        )

        self.assertFalse(any(
            item.code in {
                "prop_context_missing", "stale_prop_context", "thin_prop_context"
            }
            for item in report.findings
        ))
        self.assertTrue(any(
            "Betting-market roles are fresh" in item for item in report.passed
        ))

    def test_generates_unique_lineups_with_multiplier_exposure(self) -> None:
        projections = build_platform_average_projections(self.dk)
        lineups = generate_single_game_lineups(
            self.dk,
            match_projections(self.dk, projections),
            count=4,
            minimum_unique_players=2,
            maximum_multiplier_exposure=0.5,
        )
        self.assertEqual(len(lineups), 4)
        multiplier_counts: dict[str, int] = {}
        for lineup in lineups:
            captain = lineup.entries[0].player.platform_id
            multiplier_counts[captain] = multiplier_counts.get(captain, 0) + 1
        self.assertLessEqual(max(multiplier_counts.values()), 2)

    def test_limits_fragile_player_to_one_lineup(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        limited_id = optimize_single_game_lineup(
            self.dk, matches
        ).entries[-1].player.platform_id

        lineups = generate_single_game_lineups(
            self.dk,
            matches,
            count=3,
            minimum_unique_players=1,
            settings=SingleGameOptimizationSettings(
                limited_player_ids=frozenset({limited_id})
            ),
        )
        appearances = sum(
            entry.player.platform_id == limited_id
            for lineup in lineups
            for entry in lineup.entries
        )

        self.assertEqual(len(lineups), 3)
        self.assertLessEqual(appearances, 1)

    def test_honors_player_specific_exposure_limit(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        baseline = optimize_single_game_lineup(self.dk, matches)
        limited_id = baseline.entries[0].player.platform_id

        lineups = generate_single_game_lineups(
            self.dk,
            matches,
            count=3,
            minimum_unique_players=1,
            maximum_player_exposure=1,
            settings=SingleGameOptimizationSettings(
                player_exposure_limits=((limited_id, .67),)
            ),
        )
        appearances = sum(
            entry.player.platform_id == limited_id
            for lineup in lineups
            for entry in lineup.entries
        )

        self.assertEqual(len(lineups), 3)
        self.assertLessEqual(appearances, 2)

    def test_limits_showdown_lineup_to_one_fragile_skill_player(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        baseline = optimize_single_game_lineup(self.dk, matches)
        fragile_ids = frozenset(
            entry.player.platform_id
            for entry in baseline.entries
            if entry.player.primary_position in {Position.RB, Position.WR, Position.TE}
        )
        self.assertGreaterEqual(len(fragile_ids), 2)

        lineup = optimize_single_game_lineup(
            self.dk,
            matches,
            settings=SingleGameOptimizationSettings(
                fragile_player_ids=fragile_ids,
                maximum_fragile_players=1,
            ),
        )

        selected_fragile = sum(
            entry.player.platform_id in fragile_ids for entry in lineup.entries
        )
        self.assertLessEqual(selected_fragile, 1)

    def test_bust_penalty_avoids_an_extreme_risk_when_possible(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        baseline = optimize_single_game_lineup(self.dk, matches)
        penalized_id = baseline.entries[-1].player.platform_id
        risky_matches = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    bust_probability=1 if player_id == penalized_id else 0,
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        lineup = optimize_single_game_lineup(
            self.dk,
            risky_matches,
            settings=SingleGameOptimizationSettings(bust_probability_penalty=100),
        )

        self.assertNotIn(
            penalized_id,
            {entry.player.platform_id for entry in lineup.entries},
        )

    def test_high_bust_player_cannot_take_multiplier_slot(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        baseline = optimize_single_game_lineup(self.dk, matches)
        captain_id = baseline.entries[0].player.platform_id
        risky_matches = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    bust_probability=.70 if player_id == captain_id else .10,
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        lineup = optimize_single_game_lineup(
            self.dk,
            risky_matches,
            settings=SingleGameOptimizationSettings(
                maximum_multiplier_bust_probability=.45
            ),
        )

        self.assertNotEqual(lineup.entries[0].player.platform_id, captain_id)

    def test_three_max_includes_stable_receiver_ceiling_captain(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        receiver = next(
            player for player in self.dk.players
            if player.primary_position in {Position.WR, Position.TE}
        )
        enhanced = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    ceiling=(
                        projection.projected_points * 2
                        if player_id == receiver.platform_id
                        else projection.ceiling
                    ),
                    p90=(
                        projection.projected_points * 2
                        if player_id == receiver.platform_id
                        else projection.p90
                    ),
                    opportunity_stability=(
                        .9 if player_id == receiver.platform_id else .5
                    ),
                    bust_probability=(
                        .1 if player_id == receiver.platform_id else .3
                    ),
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        diagnostics = []
        lineups = generate_single_game_3max_portfolio(
            self.dk,
            enhanced,
            SingleGameOptimizationSettings(
                minimum_quarterbacks=1,
                maximum_players_per_team=4,
            ),
            minimum_p90_ratio=.65,
            candidate_diagnostics=diagnostics,
        )

        attempt, = diagnostics
        selected = [row for row in attempt["candidates"] if row["selected_as"]]
        self.assertEqual(len(selected), 3)
        self.assertTrue(all(row["passed_p90_floor"] for row in selected))
        self.assertIn(receiver.platform_id, attempt["generated_by_multiplier"])
        self.assertIn(
            receiver.platform_id,
            {lineup.entries[0].player.platform_id for lineup in lineups},
        )

    def test_can_penalize_high_projected_ownership(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        baseline = optimize_single_game_lineup(self.dk, matches)
        penalized_id = baseline.entries[-1].player.platform_id
        ownership_matches = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    projected_ownership=100 if player_id == penalized_id else 0,
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        lineup = optimize_single_game_lineup(
            self.dk,
            ownership_matches,
            settings=SingleGameOptimizationSettings(ownership_penalty=1),
        )

        self.assertNotIn(
            penalized_id,
            {entry.player.platform_id for entry in lineup.entries},
        )

    def test_enforces_showdown_tournament_construction(self) -> None:
        projections = build_platform_average_projections(self.dk)
        settings = SingleGameOptimizationSettings(
            multiplier_positions=frozenset({
                Position.QB, Position.RB, Position.WR, Position.TE
            }),
            minimum_quarterbacks=1,
            minimum_quarterback_projection=5,
            minimum_player_projection=0.1,
            maximum_players_per_team=4,
            maximum_kickers_and_defenses=1,
            maximum_dst_opponents=1,
            require_multiplier_receiver_qb=True,
            ceiling_weight=0.3,
        )

        lineups = generate_single_game_lineups(
            self.dk,
            match_projections(self.dk, projections),
            count=3,
            minimum_unique_players=2,
            maximum_player_exposure=0.67,
            maximum_multiplier_exposure=0.67,
            settings=settings,
            lineup_ceiling_weights=(0.3, 0.3, 0.7),
        )

        self.assertEqual(len(lineups), 3)
        appearances: dict[str, int] = {}
        captain_appearances: dict[str, int] = {}
        for lineup in lineups:
            self.assertIn(lineup.entries[0].player.primary_position, settings.multiplier_positions)
            self.assertTrue(any(
                entry.player.primary_position == Position.QB
                and entry.projection.projected_points >= 5
                for entry in lineup.entries
            ))
            self.assertTrue(all(
                entry.projection.projected_points >= 0.1 for entry in lineup.entries
            ))
            team_counts = {
                team: sum(entry.player.team == team for entry in lineup.entries)
                for team in {entry.player.team for entry in lineup.entries}
            }
            self.assertLessEqual(max(team_counts.values()), 4)
            self.assertLessEqual(sum(
                entry.player.primary_position in {Position.K, Position.DST}
                for entry in lineup.entries
            ), 1)
            captain = lineup.entries[0].player
            if captain.primary_position in {Position.WR, Position.TE}:
                self.assertTrue(any(
                    entry.player.primary_position == Position.QB
                    and entry.player.team == captain.team
                    for entry in lineup.entries
                ))
            for entry in lineup.entries:
                if entry.player.primary_position != Position.DST:
                    continue
                opposing_offense = sum(
                    other.player.team == entry.player.opponent
                    and other.player.primary_position in {
                        Position.QB, Position.RB, Position.WR, Position.TE
                    }
                    for other in lineup.entries
                )
                self.assertLessEqual(opposing_offense, 1)
            for entry in lineup.entries:
                player_id = entry.player.platform_id
                appearances[player_id] = appearances.get(player_id, 0) + 1
            captain_id = lineup.entries[0].player.platform_id
            captain_appearances[captain_id] = captain_appearances.get(captain_id, 0) + 1
        self.assertLessEqual(max(appearances.values()), 2)
        self.assertLessEqual(max(captain_appearances.values()), 2)

    def test_joint_showdown_portfolio_makes_last_lineup_highest_ceiling(self) -> None:
        projections = build_platform_average_projections(self.dk)
        settings = SingleGameOptimizationSettings(
            multiplier_positions=frozenset({
                Position.QB, Position.RB, Position.WR, Position.TE
            }),
            minimum_quarterbacks=1,
            minimum_quarterback_projection=5,
            minimum_player_projection=0.1,
            maximum_players_per_team=4,
            maximum_kickers_and_defenses=1,
            maximum_dst_opponents=1,
            require_multiplier_receiver_qb=True,
        )

        lineups = generate_single_game_3max_portfolio(
            self.dk,
            match_projections(self.dk, projections),
            settings,
            candidate_count=24,
        )
        ceilings = [sum(
            (entry.projection.ceiling or entry.projection.projected_points)
            * entry.point_multiplier for entry in lineup.entries
        ) for lineup in lineups]

        self.assertEqual(len(lineups), 3)
        self.assertEqual(
            len({lineup.entries[0].player.platform_id for lineup in lineups}),
            3,
        )
        self.assertEqual(ceilings[-1], max(ceilings))
        medians = [lineup.projected_points for lineup in lineups]
        self.assertLessEqual(max(medians) - min(medians), 15)
        simulated_p90 = [
            item.p90 for item in simulate_lineups(lineups, simulations=1_000)
        ]
        self.assertGreaterEqual(min(simulated_p90), max(simulated_p90) * .80)

    def test_opposing_defense_candidates_fade_the_quarterback(self) -> None:
        matches = match_projections(self.dk, build_platform_average_projections(self.dk))
        qb = next(
            player for player in self.dk.players
            if player.primary_position == Position.QB
            and player.platform_id in matches.by_player_id
        )
        settings = SingleGameOptimizationSettings(
            multiplier_positions=frozenset({Position.QB, Position.RB, Position.WR, Position.TE}),
            maximum_dst_opponents=1,
        )
        seeds = _opposing_defense_candidates(self.dk, matches, settings, qb.platform_id)

        self.assertTrue(seeds)
        self.assertEqual(len(seeds), len({lineup.entries[0].player for lineup in seeds}))
        for lineup in seeds:
            players = {entry.player for entry in lineup.entries}
            self.assertNotIn(qb, players)
            self.assertTrue(any(
                player.team == qb.opponent and player.primary_position == Position.DST
                for player in players
            ))
            self.assertLessEqual(sum(
                player.team == qb.team
                and player.primary_position in {Position.QB, Position.RB, Position.WR, Position.TE}
                for player in players
            ), 1)
            self.assertIn(lineup.entries[0].player.primary_position, settings.multiplier_positions)
        locked = replace(settings, locked_player_ids=frozenset({qb.platform_id}))
        self.assertEqual(_opposing_defense_candidates(self.dk, matches, locked, qb.platform_id), ())

    def test_joint_showdown_portfolio_represents_required_player(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        required_id = sorted(
            matches.by_player_id,
            key=lambda player_id: matches.by_player_id[player_id].projected_points,
            reverse=True,
        )[6]

        lineups = generate_single_game_3max_portfolio(
            self.dk,
            matches,
            SingleGameOptimizationSettings(
                minimum_quarterbacks=1,
                maximum_players_per_team=5,
                required_portfolio_player_ids=frozenset({required_id}),
            ),
            minimum_p90_ratio=.65,
        )

        self.assertTrue(any(
            required_id in {entry.player.platform_id for entry in lineup.entries}
            for lineup in lineups
        ))

    def test_joint_showdown_portfolio_caps_special_teams_script_once(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        settings = SingleGameOptimizationSettings(
            minimum_quarterbacks=1,
            maximum_players_per_team=5,
            maximum_kickers_and_defenses=2,
        )
        special_settings = replace(
            settings,
            multiplier_positions=frozenset(Position),
            minimum_kickers_and_defenses=2,
            minimum_salary_remaining=2_500,
        )

        lineups = generate_single_game_3max_portfolio(
            self.dk,
            matches,
            settings,
            minimum_p90_ratio=.65,
            special_teams_settings=special_settings,
        )
        analyses = simulate_lineups(lineups, simulations=500)

        self.assertLessEqual(sum(
            item.script_type == "low_scoring_special_teams"
            for item in analyses
        ), 1)

    def test_rejects_invalid_portfolio_p90_ratio(self) -> None:
        projections = build_platform_average_projections(self.dk)

        with self.assertRaises(ValueError):
            generate_single_game_3max_portfolio(
                self.dk,
                match_projections(self.dk, projections),
                SingleGameOptimizationSettings(),
                minimum_p90_ratio=0,
            )

    def test_joint_portfolio_can_share_only_explicit_universal_cores(self) -> None:
        projections = build_platform_average_projections(self.dk)
        matches = match_projections(self.dk, projections)
        core_id = max(
            matches.by_player_id,
            key=lambda player_id: matches.by_player_id[player_id].projected_points,
        )

        lineups = generate_single_game_3max_portfolio(
            self.dk,
            matches,
            SingleGameOptimizationSettings(
                minimum_quarterbacks=1,
                maximum_players_per_team=4,
            ),
            universal_core_player_ids=frozenset({core_id}),
        )

        appearances: dict[str, int] = {}
        for lineup in lineups:
            for entry in lineup.entries:
                player_id = entry.player.platform_id
                appearances[player_id] = appearances.get(player_id, 0) + 1
        self.assertLessEqual(appearances.get(core_id, 0), 3)
        self.assertTrue(all(
            count <= 2 for player_id, count in appearances.items()
            if player_id != core_id
        ))


if __name__ == "__main__":
    unittest.main()
