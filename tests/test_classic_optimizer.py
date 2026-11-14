from __future__ import annotations

import unittest
from collections import Counter
from dataclasses import replace

from dfs_optimizer.importers import ProjectionMatchResult
from dfs_optimizer.models import (
    ContestFormat,
    Platform,
    Player,
    Position,
    Projection,
    Slate,
    Sport,
)
from dfs_optimizer.optimization import (
    ClassicOptimizationSettings,
    LineupOptimizationError,
    generate_classic_3max_portfolio,
    generate_classic_lineups,
    optimize_classic_lineup,
)
from dfs_optimizer.optimization.classic import (
    _secondary_role_lineup_allowed,
    _stack_combinations,
)


def player(
    player_id: str, position: Position, salary: int, points: float, team: str
) -> tuple[Player, Projection]:
    item = Player(
        platform_id=player_id,
        name=f"Player {player_id}",
        primary_position=position,
        roster_positions=(position,),
        salary=salary,
        team=team,
        opponent="OPP",
        game=f"{team}@OPP",
    )
    projection = Projection(
        name=item.name, team=team, projected_points=points, platform_id=player_id
    )
    return item, projection


def make_slate(platform: Platform) -> tuple[Slate, ProjectionMatchResult]:
    cap_salary = 5_000 if platform == Platform.DRAFTKINGS else 6_000
    specifications = [
        ("qb1", Position.QB, cap_salary, 25, "AAA"),
        ("qb2", Position.QB, cap_salary, 15, "BBB"),
        ("rb1", Position.RB, cap_salary, 22, "AAA"),
        ("rb2", Position.RB, cap_salary, 21, "BBB"),
        ("rb3", Position.RB, cap_salary, 20, "CCC"),
        ("rb4", Position.RB, cap_salary, 5, "DDD"),
        ("wr1", Position.WR, cap_salary, 24, "AAA"),
        ("wr2", Position.WR, cap_salary, 23, "BBB"),
        ("wr3", Position.WR, cap_salary, 19, "CCC"),
        ("wr4", Position.WR, cap_salary, 10, "DDD"),
        ("wr5", Position.WR, cap_salary, 4, "EEE"),
        ("te1", Position.TE, cap_salary, 18, "AAA"),
        ("te2", Position.TE, cap_salary, 9, "BBB"),
        ("te3", Position.TE, cap_salary, 3, "CCC"),
        ("dst1", Position.DST, cap_salary, 12, "AAA"),
        ("dst2", Position.DST, cap_salary, 8, "BBB"),
    ]
    pairs = [player(*specification) for specification in specifications]
    players = tuple(item for item, _ in pairs)
    projections = {item.platform_id: projection for item, projection in pairs}
    slate = Slate(
        platform=platform,
        contest_format=ContestFormat.CLASSIC,
        players=players,
        source_name="synthetic.csv",
    )
    return slate, ProjectionMatchResult(projections, (), ())


class ClassicOptimizerTests(unittest.TestCase):
    def test_secondary_role_cluster_requires_elite_simulated_upside(self) -> None:
        self.assertFalse(_secondary_role_lineup_allowed(2, 170.6, 181.0, 1, .95))
        self.assertTrue(_secondary_role_lineup_allowed(2, 172.0, 181.0, 1, .95))

    def test_single_secondary_role_player_never_needs_exception(self) -> None:
        self.assertTrue(_secondary_role_lineup_allowed(1, 140.0, 181.0, 1, .95))

    def test_can_require_two_quarterbacks_for_cfb_superflex(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        slate = replace(slate, sport=Sport.CFB)

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(minimum_quarterbacks=2),
        )

        self.assertEqual(
            sum(entry.player.primary_position == Position.QB for entry in lineup.entries),
            2,
        )

    def test_portfolio_projection_floor_tracks_first_lineup(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=2,
            minimum_unique_players=1,
            minimum_projection_ratio=.95,
        )

        self.assertEqual(len(lineups), 2)
        self.assertGreaterEqual(
            lineups[1].projected_points,
            lineups[0].projected_points * .95,
        )

    def test_two_lineup_portfolio_can_share_core_at_full_exposure(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=2,
            minimum_unique_players=3,
            maximum_player_exposure=1.0,
        )

        first = {entry.player.platform_id for entry in lineups[0].entries}
        second = {entry.player.platform_id for entry in lineups[1].entries}
        self.assertGreater(len(first & second), 0)
        self.assertGreaterEqual(len(first - second), 3)

    def test_scales_player_specific_exposure_cap_with_portfolio_size(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        settings = ClassicOptimizationSettings(
            player_exposure_limits=(("wr1", .50),)
        )

        for count, expected_maximum in ((3, 1), (10, 5), (20, 10)):
            with self.subTest(count=count):
                lineups = generate_classic_lineups(
                    slate,
                    matches,
                    count=count,
                    minimum_unique_players=1,
                    settings=settings,
                )
                appearances = sum(
                    entry.player.platform_id == "wr1"
                    for lineup in lineups
                    for entry in lineup.entries
                )
                self.assertEqual(len(lineups), count)
                self.assertLessEqual(appearances, expected_maximum)

    def test_rejects_invalid_player_specific_exposure_cap(self) -> None:
        with self.assertRaisesRegex(ValueError, "player exposure limits"):
            ClassicOptimizationSettings(player_exposure_limits=(("wr1", 0),))

    def test_limits_fragile_players_per_lineup(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        fragile_ids = frozenset({"rb1", "wr1", "te1"})

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(
                fragile_player_ids=fragile_ids,
                maximum_fragile_players=1,
            ),
        )

        selected_ids = {entry.player.platform_id for entry in lineup.entries}
        self.assertLessEqual(len(selected_ids & fragile_ids), 1)

    def test_can_exclude_severe_bust_players_from_balanced_build(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        matches = ProjectionMatchResult(
            {
                player_id: replace(
                    projection,
                    bust_probability=.65 if player_id in {"rb1", "wr1"} else .20,
                )
                for player_id, projection in matches.by_player_id.items()
            },
            (),
            (),
        )

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(
                maximum_severe_bust_players=0,
            ),
        )

        selected_ids = {entry.player.platform_id for entry in lineup.entries}
        self.assertFalse(selected_ids & {"rb1", "wr1"})

    def test_weak_tight_end_cannot_be_used_with_second_tight_end(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        matches = ProjectionMatchResult(
            {
                player_id: replace(
                    projection,
                    floor=(2 if player_id == "te2" else 8),
                    bust_probability=(.50 if player_id == "te2" else .20),
                )
                for player_id, projection in matches.by_player_id.items()
            },
            (),
            (),
        )

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(
                locked_player_ids=frozenset({"te2"}),
                second_tight_end_minimum_projection=9,
                second_tight_end_minimum_floor=4,
                second_tight_end_maximum_bust_probability=.40,
            ),
        )

        self.assertEqual(
            sum(entry.player.primary_position == Position.TE for entry in lineup.entries),
            1,
        )

    def test_avoids_opposing_running_backs(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        players = tuple(
            replace(player, opponent="BBB" if player.platform_id == "rb1" else
                    "AAA" if player.platform_id == "rb2" else player.opponent)
            for player in slate.players
        )
        slate = replace(slate, players=players)

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(
                locked_player_ids=frozenset({"rb1"}),
                avoid_opposing_running_backs=True,
            ),
        )

        selected_ids = {entry.player.platform_id for entry in lineup.entries}
        self.assertNotIn("rb2", selected_ids)

    def test_four_player_team_requires_opponent_bring_back(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        players = tuple(
            replace(player, opponent="AAA")
            if player.team == "BBB" else player
            for player in slate.players
        )
        slate = replace(slate, players=players)

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(
                locked_player_ids=frozenset({"qb1", "rb1", "wr1", "te1"}),
                require_bring_back_for_four_player_team=True,
            ),
        )

        self.assertTrue(any(
            entry.player.team == "BBB" for entry in lineup.entries
        ))

    def test_selects_three_lineups_as_a_joint_portfolio(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        extra_specs = (
            [(f"rbx{i}", Position.RB, 8 - i / 10, f"R{i}") for i in range(5)]
            + [(f"wrx{i}", Position.WR, 8 - i / 10, f"W{i}") for i in range(7)]
            + [(f"tex{i}", Position.TE, 8 - i / 10, f"T{i}") for i in range(3)]
            + [(f"dstx{i}", Position.DST, 8 - i / 10, f"D{i}") for i in range(2)]
        )
        extra_pairs = [
            player(player_id, position, 5_000, points, team)
            for player_id, position, points, team in extra_specs
        ]
        slate = replace(
            slate,
            players=slate.players + tuple(item for item, _ in extra_pairs),
        )
        matches = ProjectionMatchResult(
            matches.by_player_id
            | {item.platform_id: projection for item, projection in extra_pairs},
            (),
            (),
        )

        candidate_diagnostics = {}
        lineups = generate_classic_3max_portfolio(
            slate,
            matches,
            ClassicOptimizationSettings(
                limited_player_ids=frozenset({"wr1"})
            ),
            candidate_count=8,
            candidate_diagnostics=candidate_diagnostics,
        )
        appearances = Counter(
            entry.player.platform_id for lineup in lineups for entry in lineup.entries
        )
        player_sets = [
            {entry.player.platform_id for entry in lineup.entries} for lineup in lineups
        ]

        self.assertEqual(len(lineups), 3)
        self.assertLessEqual(max(appearances.values()), 2)
        self.assertLessEqual(appearances["wr1"], 1)
        self.assertGreaterEqual(candidate_diagnostics["candidate_count"], 3)
        self.assertGreater(candidate_diagnostics["player_coverage"], 0)
        self.assertGreaterEqual(candidate_diagnostics["quarterbacks_considered"], 1)
        self.assertIn("projection_floor_relaxed", candidate_diagnostics)
        self.assertEqual(
            len({
                entry.player.platform_id
                for lineup in lineups
                for entry in lineup.entries
                if entry.player.primary_position == Position.DST
            }),
            3,
        )
        for left_index, left in enumerate(player_sets):
            for right in player_sets[left_index + 1:]:
                self.assertGreaterEqual(len(left - right), 3)

        strict_diagnostics = {}
        strict = generate_classic_3max_portfolio(
            slate,
            matches,
            ClassicOptimizationSettings(),
            candidate_count=8,
            minimum_projection_ratio=0,
            candidate_diagnostics=strict_diagnostics,
        )
        self.assertFalse(strict_diagnostics["projection_floor_relaxed"])
        self.assertTrue(all(
            lineup.projected_points >= strict_diagnostics["projection_floor"]
            for lineup in strict
        ))

        fallback_diagnostics = {}
        fallback = generate_classic_3max_portfolio(
            slate,
            matches,
            ClassicOptimizationSettings(),
            candidate_count=8,
            minimum_projection_ratio=1.0,
            candidate_diagnostics=fallback_diagnostics,
        )
        self.assertEqual(len(fallback), 3)
        self.assertTrue(fallback_diagnostics["projection_floor_relaxed"])

    def test_three_max_keeps_bring_back_for_balanced_entries_only(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        opponents = {
            "AAA": "BBB", "BBB": "AAA", "CCC": "DDD",
            "DDD": "CCC", "EEE": "AAA",
        }
        slate = replace(
            slate,
            players=tuple(
                replace(
                    item,
                    opponent=opponents[item.team],
                    game="@".join(sorted((item.team, opponents[item.team]))),
                )
                for item in slate.players
            ),
        )
        extra_pairs = [
            player(f"wrx{i}", Position.WR, 5_000, 9 - i / 10, team)
            for i, team in enumerate(("AAA", "BBB", "CCC", "DDD", "AAA", "BBB"))
        ] + [
            player(f"dstx{i}", Position.DST, 5_000, 6 - i / 10, team)
            for i, team in enumerate(("CCC", "DDD", "EEE"))
        ]
        adjusted_extras = []
        for item, projection in extra_pairs:
            opponent = opponents[item.team]
            adjusted_extras.append((
                replace(item, opponent=opponent, game="@".join(sorted((item.team, opponent)))),
                projection,
            ))
        slate = replace(
            slate, players=slate.players + tuple(item for item, _ in adjusted_extras)
        )
        matches = ProjectionMatchResult(
            matches.by_player_id | {
                item.platform_id: projection
                for item, projection in adjusted_extras
            }, (), (),
        )

        lineups = generate_classic_3max_portfolio(
            slate, matches,
            ClassicOptimizationSettings(
                qb_stack_size=1,
                require_opponent_bring_back=True,
                avoid_dst_opponents=False,
            ),
            minimum_unique_players=1,
            maximum_player_appearances=3,
            maximum_dst_appearances=3,
            candidate_count=12,
        )

        for lineup in lineups[:2]:
            quarterback = next(
                entry.player for entry in lineup.entries
                if entry.player.primary_position == Position.QB
            )
            self.assertTrue(any(
                entry.player.team == quarterback.opponent
                and entry.player.primary_position in {
                    Position.RB, Position.WR, Position.TE
                }
                for entry in lineup.entries
            ))

        mixed_portfolio = generate_classic_3max_portfolio(
            slate, matches,
            ClassicOptimizationSettings(
                qb_stack_size=1,
                unique_primary_stacks=True,
                minimum_portfolio_bring_backs=1,
                avoid_dst_opponents=False,
            ),
            minimum_unique_players=1,
            maximum_player_appearances=3,
            maximum_dst_appearances=3,
            candidate_count=8,
        )
        self.assertTrue(any(
            any(
                entry.player.team == quarterback.opponent
                and entry.player.primary_position in {
                    Position.RB, Position.WR, Position.TE
                }
                for entry in lineup.entries
            )
            for lineup in mixed_portfolio
            for quarterback in [next(
                entry.player for entry in lineup.entries
                if entry.player.primary_position == Position.QB
            )]
        ))

    def test_builds_optimal_draftkings_lineup(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        lineup = optimize_classic_lineup(slate, matches)

        self.assertEqual(len(lineup.entries), 9)
        self.assertEqual(lineup.salary, 45_000)
        self.assertEqual(lineup.projected_points, 184)
        self.assertEqual(len({entry.player.platform_id for entry in lineup.entries}), 9)
        self.assertGreaterEqual(len({entry.player.team for entry in lineup.entries}), 2)
        self.assertGreaterEqual(len({entry.player.game for entry in lineup.entries}), 2)

    def test_builds_optimal_fanduel_lineup(self) -> None:
        slate, matches = make_slate(Platform.FANDUEL)
        lineup = optimize_classic_lineup(slate, matches)

        self.assertEqual(len(lineup.entries), 9)
        self.assertEqual(lineup.salary, 54_000)
        self.assertLessEqual(lineup.salary, 60_000)
        team_counts = Counter(entry.player.team for entry in lineup.entries)
        self.assertGreaterEqual(len(team_counts), 3)
        self.assertLessEqual(max(team_counts.values()), 4)

    def test_rejects_too_few_projected_players(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        reduced = ProjectionMatchResult(
            dict(list(matches.by_player_id.items())[:8]), (), slate.players[8:]
        )
        with self.assertRaisesRegex(LineupOptimizationError, "at least 9"):
            optimize_classic_lineup(slate, reduced)

    def test_honors_locks_and_exclusions(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        settings = ClassicOptimizationSettings(
            locked_player_ids=frozenset({"qb2"}),
            excluded_player_ids=frozenset({"wr1"}),
        )
        lineup = optimize_classic_lineup(slate, matches, settings=settings)
        ids = {entry.player.platform_id for entry in lineup.entries}

        self.assertIn("qb2", ids)
        self.assertNotIn("wr1", ids)

    def test_requires_qb_pass_catcher_stack(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        settings = ClassicOptimizationSettings(qb_stack_size=2)
        lineup = optimize_classic_lineup(slate, matches, settings=settings)
        qb = next(entry.player for entry in lineup.entries if entry.player.primary_position == Position.QB)
        pass_catchers = [
            entry for entry in lineup.entries
            if entry.player.team == qb.team
            and entry.player.primary_position in {Position.WR, Position.TE}
        ]
        self.assertGreaterEqual(len(pass_catchers), 2)

    def test_generates_lineups_with_minimum_uniqueness(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        lineups = generate_classic_lineups(
            slate, matches, count=3, minimum_unique_players=2
        )

        self.assertEqual(len(lineups), 3)
        ids = [{entry.player.platform_id for entry in lineup.entries} for lineup in lineups]
        for left_index, left in enumerate(ids):
            for right in ids[left_index + 1 :]:
                self.assertGreaterEqual(len(left - right), 2)

    def test_rejects_unavailable_lock(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        with self.assertRaisesRegex(LineupOptimizationError, "locked players"):
            optimize_classic_lineup(
                slate,
                matches,
                settings=ClassicOptimizationSettings(
                    locked_player_ids=frozenset({"missing"})
                ),
            )

    def test_enforces_portfolio_exposure_cap(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        balanced_matches = ProjectionMatchResult(
            {
                player_id: Projection(
                    name=projection.name,
                    team=projection.team,
                    projected_points=10,
                    platform_id=player_id,
                )
                for player_id, projection in matches.by_player_id.items()
            },
            (),
            (),
        )
        lineups = generate_classic_lineups(
            slate,
            balanced_matches,
            count=4,
            minimum_unique_players=1,
            maximum_player_exposure=0.75,
        )
        appearances: dict[str, int] = {}
        for lineup in lineups:
            for entry in lineup.entries:
                player_id = entry.player.platform_id
                appearances[player_id] = appearances.get(player_id, 0) + 1

        self.assertTrue(appearances)
        self.assertEqual(len(lineups), 4)
        self.assertLessEqual(max(appearances.values()), 3)

    def test_limits_fragile_player_to_one_lineup(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        first_lineup = optimize_classic_lineup(slate, matches)
        limited_id = first_lineup.entries[0].player.platform_id

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=3,
            minimum_unique_players=1,
            settings=ClassicOptimizationSettings(
                limited_player_ids=frozenset({limited_id})
            ),
        )
        appearances = Counter(
            entry.player.platform_id for lineup in lineups for entry in lineup.entries
        )

        self.assertEqual(len(lineups), 3)
        self.assertLessEqual(appearances[limited_id], 1)

    def test_fractional_exposure_never_exceeds_requested_maximum(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=3,
            minimum_unique_players=1,
            maximum_player_exposure=0.67,
        )
        appearances = Counter(
            entry.player.platform_id for lineup in lineups for entry in lineup.entries
        )

        self.assertGreaterEqual(len(lineups), 2)
        self.assertLessEqual(max(appearances.values()), 2)

    def test_lock_overrides_portfolio_exposure_cap(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        extra_pairs = [
            player("rb5", Position.RB, 5_000, 8, "EEE"),
            player("rb6", Position.RB, 5_000, 7, "FFF"),
            player("wr6", Position.WR, 5_000, 8, "FFF"),
            player("wr7", Position.WR, 5_000, 7, "GGG"),
            player("te4", Position.TE, 5_000, 7, "GGG"),
            player("dst3", Position.DST, 5_000, 7, "CCC"),
        ]
        slate = replace(
            slate,
            players=slate.players + tuple(item for item, _ in extra_pairs),
        )
        matches = ProjectionMatchResult(
            matches.by_player_id
            | {item.platform_id: projection for item, projection in extra_pairs},
            (),
            (),
        )

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=3,
            minimum_unique_players=1,
            maximum_player_exposure=0.67,
            settings=ClassicOptimizationSettings(
                locked_player_ids=frozenset({"qb1"})
            ),
        )
        appearances = Counter(
            entry.player.platform_id for lineup in lineups for entry in lineup.entries
        )

        self.assertEqual(len(lineups), 3)
        self.assertEqual(appearances["qb1"], 3)
        self.assertLessEqual(
            max(count for player_id, count in appearances.items() if player_id != "qb1"),
            2,
        )

    def test_enforces_separate_qb_exposure_cap(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=3,
            minimum_unique_players=1,
            maximum_player_exposure=1,
            maximum_qb_exposure=0.67,
        )
        quarterbacks = Counter(
            entry.player.platform_id
            for lineup in lineups
            for entry in lineup.entries
            if entry.player.primary_position == Position.QB
        )

        self.assertEqual(len(lineups), 3)
        self.assertLessEqual(max(quarterbacks.values()), 2)

    def test_enforces_separate_dst_exposure_cap(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=3,
            minimum_unique_players=1,
            maximum_player_exposure=1,
            maximum_dst_exposure=0.67,
        )
        defenses = Counter(
            entry.player.platform_id
            for lineup in lineups
            for entry in lineup.entries
            if entry.player.primary_position == Position.DST
        )

        self.assertEqual(len(lineups), 3)
        self.assertLessEqual(max(defenses.values()), 2)

    def test_stack_partner_must_clear_projection_minimum(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        lineup = optimize_classic_lineup(
            slate,
            matches,
            settings=ClassicOptimizationSettings(
                qb_stack_size=1,
                minimum_stack_projection=20,
            ),
        )
        quarterback = next(
            entry.player for entry in lineup.entries
            if entry.player.primary_position == Position.QB
        )
        qualifying_teammates = [
            entry for entry in lineup.entries
            if entry.player.team == quarterback.team
            and entry.player.primary_position in {Position.WR, Position.TE}
            and entry.projection.projected_points >= 20
        ]

        self.assertTrue(qualifying_teammates)

    def test_rejects_stack_when_no_partner_clears_ceiling(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)

        with self.assertRaises(LineupOptimizationError):
            optimize_classic_lineup(
                slate,
                matches,
                settings=ClassicOptimizationSettings(
                    qb_stack_size=1,
                    minimum_stack_ceiling=25,
                ),
            )

    def test_prevents_repeated_primary_stack_combination(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        slate = replace(
            slate,
            players=tuple(
                replace(
                    player,
                    opponent="BBB" if player.team == "AAA" else "AAA",
                    game=(
                        "AAA@BBB"
                        if player.team in {"AAA", "BBB"}
                        else "CCC@DDD"
                    ),
                )
                for player in slate.players
            ),
        )

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=2,
            settings=ClassicOptimizationSettings(
                qb_stack_size=1,
                require_opponent_bring_back=True,
                unique_primary_stacks=True,
                avoid_dst_opponents=False,
            ),
        )

        self.assertEqual(len(lineups), 2)
        self.assertFalse(set(_stack_combinations(lineups[0])) & set(_stack_combinations(lineups[1])))

    def test_prevents_repeated_primary_stack_without_bring_back(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        slate = replace(
            slate,
            players=tuple(
                replace(
                    player,
                    opponent="ZZZ",
                )
                for player in slate.players
            ),
        )

        lineups = generate_classic_lineups(
            slate,
            matches,
            count=2,
            settings=ClassicOptimizationSettings(
                qb_stack_size=1,
                unique_primary_stacks=True,
                avoid_dst_opponents=False,
            ),
        )

        self.assertEqual(len(lineups), 2)
        first = {combination[:2] for combination in _stack_combinations(lineups[0])}
        second = {combination[:2] for combination in _stack_combinations(lineups[1])}
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertFalse(first & second)

    def test_can_optimize_for_ceiling_instead_of_median(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        ceiling_matches = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    ceiling=50 if player_id == "qb2" else projection.projected_points,
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        lineup = optimize_classic_lineup(
            slate,
            ceiling_matches,
            settings=ClassicOptimizationSettings(ceiling_weight=1),
        )

        ids = {entry.player.platform_id for entry in lineup.entries}
        self.assertIn("qb2", ids)

    def test_can_assign_a_different_ceiling_objective_to_each_lineup(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        ceiling_matches = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    ceiling=50 if player_id == "qb2" else projection.projected_points,
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        lineups = generate_classic_lineups(
            slate,
            ceiling_matches,
            count=2,
            minimum_unique_players=1,
            lineup_ceiling_weights=(0, 1),
        )

        quarterbacks = [
            next(
                entry.player.platform_id
                for entry in lineup.entries
                if entry.player.primary_position == Position.QB
            )
            for lineup in lineups
        ]
        self.assertEqual(quarterbacks, ["qb1", "qb2"])

    def test_can_penalize_high_projected_ownership(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        ownership_matches = replace(
            matches,
            by_player_id={
                player_id: replace(
                    projection,
                    projected_ownership=100 if player_id == "qb1" else 0,
                )
                for player_id, projection in matches.by_player_id.items()
            },
        )

        lineup = optimize_classic_lineup(
            slate,
            ownership_matches,
            settings=ClassicOptimizationSettings(ownership_penalty=0.2),
        )

        ids = {entry.player.platform_id for entry in lineup.entries}
        self.assertIn("qb2", ids)


if __name__ == "__main__":
    unittest.main()
