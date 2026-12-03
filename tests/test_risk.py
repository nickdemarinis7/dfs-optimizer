from __future__ import annotations

from pathlib import Path
import unittest

from dfs_optimizer.importers import import_salary_csv
from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Projection, Slate, Sport
from dfs_optimizer.services import (
    OpportunityAssessment,
    recommended_cfb_maximum_fragile_players,
    recommended_cfb_minimum_projection_ratio,
    suggest_max_once_player_ids,
    suggest_nfl_classic_downside_player_ids,
    suggest_player_exposure_limits,
    suggest_secondary_role_player_ids,
    trusted_showdown_core_ids,
)
from dfs_optimizer.services.player_context import PlayerContext
from dfs_optimizer.services.risk import suggest_default_excluded_player_ids


ROOT = Path(__file__).resolve().parents[1]


class PortfolioRiskTests(unittest.TestCase):
    def test_nfl_classic_downside_values_remain_available_but_cannot_cluster(self) -> None:
        players = (
            Player("volatile", "Volatile WR", Position.WR,
                   (Position.WR, Position.FLEX), 4800, "SEA", "SF", "SEA@SF"),
            Player("volatile-two", "Second volatile WR", Position.WR,
                   (Position.WR, Position.FLEX), 4500, "SF", "SEA", "SEA@SF"),
            Player("stable", "Stable WR", Position.WR,
                   (Position.WR, Position.FLEX), 6500, "SEA", "SF", "SEA@SF"),
            Player("star", "Volatile star", Position.WR,
                   (Position.WR, Position.FLEX), 9000, "SF", "SEA", "SEA@SF"),
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, players, "test", Sport.NFL,
        )
        projections = (
            Projection("Volatile WR", "SEA", 10, "volatile", floor=1,
                       bust_probability=.50),
            Projection("Second volatile WR", "SF", 9, "volatile-two", floor=1,
                       bust_probability=.20),
            Projection("Stable WR", "SEA", 12, "stable", floor=7,
                       bust_probability=.20),
            Projection("Volatile star", "SF", 18, "star", floor=4,
                       bust_probability=.50),
        )

        suggestions = suggest_nfl_classic_downside_player_ids(
            slate, projections
        )

        self.assertEqual(
            suggestions, frozenset({"volatile", "volatile-two"})
        )
    def test_excludes_unverified_nfl_classic_practice_squad_profile(self) -> None:
        player = Player(
            "reserve", "Devin Neal", Position.RB,
            (Position.RB, Position.FLEX), 4800, "WAS", "LAR", "LAR@WAS",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.CLASSIC, (player,), "test", Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 7.7, platform_id=player.platform_id,
            floor=2.9, ceiling=13.8, bust_probability=.375,
            opportunity_stability=None,
        )
        sleeper_context = PlayerContext(
            player.platform_id, None, None, None, True,
        )

        excluded = suggest_default_excluded_player_ids(
            slate, (projection,), (sleeper_context,)
        )

        self.assertEqual(excluded, frozenset({player.platform_id}))

    def test_confirmed_role_escapes_nfl_classic_reserve_filter(self) -> None:
        player = Player(
            "promoted", "Promoted back", Position.RB,
            (Position.RB, Position.FLEX), 4800, "WAS", "LAR", "LAR@WAS",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 8, platform_id=player.platform_id,
            opportunity_stability=None,
        )
        confirmed_context = PlayerContext(
            player.platform_id, None, None, None, True,
            expected_role="expanded", role_note="Elevated for game day",
        )

        self.assertEqual(
            suggest_default_excluded_player_ids(
                slate, (projection,), (confirmed_context,)
            ),
            frozenset(),
        )

    def test_recent_opportunity_escapes_nfl_classic_reserve_filter(self) -> None:
        player = Player(
            "active", "Active rotational back", Position.RB,
            (Position.RB, Position.FLEX), 4800, "WAS", "LAR", "LAR@WAS",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 8, platform_id=player.platform_id,
            opportunity_stability=.72,
        )
        context = PlayerContext(player.platform_id, None, None, None, True)

        self.assertEqual(
            suggest_default_excluded_player_ids(slate, (projection,), (context,)),
            frozenset(),
        )

    def test_secondary_role_cluster_uses_depth_without_penalizing_wr2(self) -> None:
        players = (
            Player("rb2", "Second running back", Position.RB, (Position.RB,), 5000, "A", "B", "A@B"),
            Player("te2", "Second tight end", Position.TE, (Position.TE,), 4000, "A", "B", "A@B"),
            Player("wr2", "Starting wideout", Position.WR, (Position.WR,), 5000, "A", "B", "A@B"),
            Player("wr3", "Package wideout", Position.WR, (Position.WR,), 4000, "A", "B", "A@B"),
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, players, "test", Sport.NFL
        )
        contexts = tuple(
            PlayerContext(
                player.platform_id,
                2 if player.platform_id != "wr3" else 3,
                None, None, True,
            )
            for player in players
        )

        result = suggest_secondary_role_player_ids(slate, contexts)

        self.assertEqual(result, frozenset({"rb2", "te2", "wr3"}))

    def test_expanded_secondary_role_is_not_cluster_risk(self) -> None:
        player = Player(
            "rb2", "Promoted back", Position.RB, (Position.RB,), 5000,
            "A", "B", "A@B",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.NFL
        )
        context = PlayerContext(
            player.platform_id, 2, None, None, True,
            expected_role="expanded", role_note="RB1 out"
        )

        self.assertEqual(
            suggest_secondary_role_player_ids(slate, (context,)), frozenset()
        )

    def test_cfb_tournament_limits_preserve_platform_specific_upside(self) -> None:
        self.assertEqual(
            recommended_cfb_maximum_fragile_players(Platform.DRAFTKINGS), 4
        )
        self.assertEqual(
            recommended_cfb_maximum_fragile_players(Platform.FANDUEL), 2
        )
        self.assertEqual(
            recommended_cfb_minimum_projection_ratio(Platform.FANDUEL, 2), .70
        )
        self.assertEqual(
            recommended_cfb_minimum_projection_ratio(Platform.DRAFTKINGS, 2), .85
        )
        self.assertEqual(
            recommended_cfb_minimum_projection_ratio(Platform.FANDUEL, 3), .80
        )
        self.assertEqual(
            recommended_cfb_minimum_projection_ratio(Platform.DRAFTKINGS, 3), .75
        )

    def test_unconfirmed_cfb_rb2_is_capped_to_one_portfolio_entry(self) -> None:
        player = Player(
            "rb2", "Committee back", Position.RB,
            (Position.RB, Position.FLEX), 5300, "UCLA", "MINN", "UCLA@MINN",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 14, platform_id=player.platform_id,
            opportunity_stability=.8, confidence_score=95,
        )
        context = PlayerContext(player.platform_id, 2, None, None, True)

        limits = suggest_player_exposure_limits(
            slate, (projection,), (context,)
        )

        self.assertEqual(limits, {player.platform_id: .50})

    def test_expanded_cfb_rb2_can_escape_depth_only_exposure_cap(self) -> None:
        player = Player(
            "rb2", "Promoted back", Position.RB,
            (Position.RB, Position.FLEX), 5300, "UCLA", "MINN", "UCLA@MINN",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 14, platform_id=player.platform_id,
            opportunity_stability=.8, confidence_score=95,
        )
        context = PlayerContext(
            player.platform_id, 2, None, None, True,
            expected_role="expanded", role_note="RB1 ruled out",
        )

        self.assertEqual(
            suggest_player_exposure_limits(slate, (projection,), (context,)), {}
        )

    def test_medium_confidence_cfb_skill_player_is_capped_once_in_three(self) -> None:
        player = Player(
            "volatile", "Volatile starter", Position.RB,
            (Position.RB, Position.FLEX), 6800, "MIZZ", "IND", "MIZZ@IND",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.CLASSIC, (player,), "test", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 14, platform_id=player.platform_id,
            floor=6, ceiling=34, bust_probability=.30,
            opportunity_stability=.40, confidence_score=71,
        )

        self.assertEqual(
            suggest_player_exposure_limits(slate, (projection,)),
            {player.platform_id: .50},
        )

    def test_expanded_full_practice_player_escapes_stale_questionable_cap(self) -> None:
        player = Player(
            "promoted", "Promoted starter", Position.RB,
            (Position.RB, Position.FLEX), 5300, "DEN", "CAR", "DEN@CAR",
            status="Q",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 14, platform_id=player.platform_id,
            opportunity_stability=.8, confidence_score=95,
        )
        context = PlayerContext(
            player.platform_id, 1, "Questionable",
            "Full Participation in Practice", True,
            expected_role="expanded", role_note="RB1",
        )

        self.assertEqual(
            suggest_player_exposure_limits(slate, (projection,), (context,)), {}
        )

    def test_questionable_limited_returner_remains_strictly_capped(self) -> None:
        player = Player(
            "returning", "Returning receiver", Position.WR,
            (Position.WR, Position.FLEX), 3800, "NE", "GB", "GB@NE",
            status="Q",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 10, platform_id=player.platform_id,
            opportunity_stability=.8, confidence_score=90,
        )
        context = PlayerContext(
            player.platform_id, 2, "Questionable",
            "Limited Participation in Practice", True,
        )

        self.assertEqual(
            suggest_player_exposure_limits(slate, (projection,), (context,)),
            {player.platform_id: .34},
        )
    def test_excludes_cfb_player_listed_in_ourlads_reserves(self) -> None:
        player = Player(
            "reserve", "Reserve receiver", Position.WR,
            (Position.WR, Position.FLEX), 3700, "WVU", "TCU", "WVU@TCU",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 11.3, platform_id=player.platform_id,
        )
        context = PlayerContext(
            player.platform_id, 99, None, None, None,
            expected_role="limited", role_note="Listed under Ourlads reserves",
        )

        excluded = suggest_default_excluded_player_ids(
            slate, (projection,), (context,)
        )

        self.assertEqual(excluded, frozenset({player.platform_id}))

    def test_showdown_universal_core_requires_stable_skill_role(self) -> None:
        quarterback = Player(
            "qb", "Starter QB", Position.QB, (Position.QB,),
            11000, "NE", "CHI", "NE@CHI",
        )
        stable_receiver = Player(
            "stable", "Stable receiver", Position.WR, (Position.WR,),
            9000, "NE", "CHI", "NE@CHI",
        )
        returning_receiver = Player(
            "returning", "Returning receiver", Position.WR, (Position.WR,),
            8600, "NE", "CHI", "NE@CHI",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.SINGLE_GAME,
            (quarterback, stable_receiver, returning_receiver), "test", Sport.NFL,
        )
        projections = (
            Projection(
                quarterback.name, quarterback.team, 22,
                platform_id=quarterback.platform_id, bust_probability=.2,
            ),
            Projection(
                stable_receiver.name, stable_receiver.team, 14,
                platform_id=stable_receiver.platform_id,
                bust_probability=.25, opportunity_stability=.85,
            ),
            Projection(
                returning_receiver.name, returning_receiver.team, 13,
                platform_id=returning_receiver.platform_id,
                bust_probability=.25, opportunity_stability=None,
            ),
        )
        assessments = tuple(
            OpportunityAssessment(
                player.platform_id, player.name, 85, "Strong", (), 1,
            )
            for player in slate.players
        )

        trusted = trusted_showdown_core_ids(
            slate, projections, (), assessments
        )

        self.assertEqual(trusted, frozenset({"qb", "stable"}))

    def test_confirmed_normal_returner_can_be_universal_core(self) -> None:
        player = Player(
            "returning", "Returning receiver", Position.WR, (Position.WR,),
            8600, "NE", "CHI", "NE@CHI",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.SINGLE_GAME, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 13, platform_id=player.platform_id,
            bust_probability=.25,
        )
        assessment = OpportunityAssessment(
            player.platform_id, player.name, 85, "Strong", (), 1,
        )
        context = PlayerContext(
            player.platform_id, 1, None, None, True,
            expected_role="normal", role_note="full workload expected",
        )

        trusted = trusted_showdown_core_ids(
            slate, (projection,), (context,), (assessment,)
        )

        self.assertEqual(trusted, frozenset({player.platform_id}))

    def test_questionable_dnp_player_cannot_be_universal_core(self) -> None:
        player = Player(
            "injured", "Questionable back", Position.RB, (Position.RB,),
            9000, "JAX", "BAL", "BAL@JAX", status="Q",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.SINGLE_GAME, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 15, platform_id=player.platform_id,
            bust_probability=.2, opportunity_stability=.9,
        )
        assessment = OpportunityAssessment(
            player.platform_id, player.name, 90, "Strong", (), 1,
        )
        context = PlayerContext(
            player.platform_id, 1, "Questionable", "DNP", True,
            expected_role="normal",
        )

        trusted = trusted_showdown_core_ids(
            slate, (projection,), (context,), (assessment,)
        )

        self.assertEqual(trusted, frozenset())

    def test_trusted_showdown_core_keeps_only_strongest_qb_and_skill_player(self) -> None:
        players = (
            Player("qb-a", "Top QB", Position.QB, (Position.QB,), 12000, "A", "B", "A@B"),
            Player("qb-b", "Other QB", Position.QB, (Position.QB,), 11000, "B", "A", "A@B"),
            Player("wr-a", "Top WR", Position.WR, (Position.WR,), 10000, "A", "B", "A@B"),
            Player("wr-b", "Other WR", Position.WR, (Position.WR,), 9000, "B", "A", "A@B"),
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.SINGLE_GAME, players, "test",
            Sport.NFL,
        )
        projections = tuple(
            Projection(
                player.name, player.team, points,
                platform_id=player.platform_id,
                bust_probability=.2, opportunity_stability=.9,
            )
            for player, points in zip(players, (22, 18, 16, 14), strict=True)
        )
        assessments = tuple(
            OpportunityAssessment(
                player.platform_id, player.name, 90, "Strong", (), 1,
            )
            for player in players
        )

        trusted = trusted_showdown_core_ids(
            slate, projections, (), assessments
        )

        self.assertEqual(trusted, frozenset({"qb-a", "wr-a"}))

    def test_nfl_fragile_opportunity_receives_strict_exposure_cap(self) -> None:
        player = Player(
            "volatile", "Volatile NFL Receiver", Position.WR,
            (Position.WR, Position.FLEX), 5000, "BUF", "NE", "BUF@NE",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 14, platform_id=player.platform_id,
            floor=1, bust_probability=.65, confidence_score=30,
            confidence_tier="Low",
        )

        self.assertEqual(
            suggest_player_exposure_limits(slate, (projection,)),
            {player.platform_id: .34},
        )

    def test_nfl_one_game_sample_is_capped_to_one_of_three(self) -> None:
        player = Player(
            "small", "Small Sample Back", Position.RB,
            (Position.RB, Position.FLEX), 3000, "GB", "DAL", "DAL@GB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 2.6, platform_id=player.platform_id,
            floor=2.6, ceiling=2.6, bust_probability=0, sample_size=1,
        )

        limits = suggest_player_exposure_limits(
            slate, (projection,),
            (PlayerContext("small", 2, None, None, True),),
        )

        self.assertEqual(limits[player.platform_id], .50)

    def test_nfl_elevated_bust_risk_is_capped_even_with_strong_role_grade(self) -> None:
        player = Player(
            "risky", "Risky starter", Position.TE,
            (Position.TE, Position.FLEX), 5000, "BAL", "PIT", "BAL@PIT",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 15, platform_id=player.platform_id,
            floor=4, ceiling=30, bust_probability=.50,
        )
        assessment = OpportunityAssessment(
            player.platform_id, player.name, 78, "Strong", (), 1,
        )

        limits = suggest_player_exposure_limits(
            slate, (projection,), (), (assessment,)
        )

        self.assertEqual(limits[player.platform_id], .34)

    def test_cfb_risk_caps_distinguish_moderate_and_severe_volatility(self) -> None:
        players = (
            Player("moderate", "Moderate", Position.WR, (Position.WR, Position.FLEX), 7000, "AAA", "BBB", "AAA@BBB"),
            Player("severe", "Severe", Position.RB, (Position.RB, Position.FLEX), 6000, "BBB", "AAA", "AAA@BBB"),
            Player("stable", "Stable", Position.WR, (Position.WR, Position.FLEX), 8000, "AAA", "BBB", "AAA@BBB"),
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, players, "test", Sport.CFB
        )
        projections = (
            Projection("Moderate", "AAA", 20, platform_id="moderate", floor=8, bust_probability=.45),
            Projection("Severe", "BBB", 16, platform_id="severe", floor=2, bust_probability=.60),
            Projection("Stable", "AAA", 21, platform_id="stable", floor=10, bust_probability=.15),
        )

        limits = suggest_player_exposure_limits(slate, projections)

        self.assertEqual(limits["moderate"], .50)
        self.assertEqual(limits["severe"], .34)
        self.assertNotIn("stable", limits)

    def test_cfb_uneven_opportunity_is_capped_to_one_of_three(self) -> None:
        player = Player(
            "uneven", "Uneven Starter", Position.WR,
            (Position.WR, Position.FLEX), 6500, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test",
            Sport.CFB,
        )
        projection = Projection(
            player.name, player.team, 15, platform_id=player.platform_id,
            floor=8, bust_probability=.30,
        )
        assessment = OpportunityAssessment(
            player.platform_id, player.name, 68, "Usable",
            ("uneven recent opportunity", "listed first on current depth chart"),
            1.0,
        )

        limits = suggest_player_exposure_limits(
            slate, (projection,), (), (assessment,)
        )

        self.assertEqual(limits[player.platform_id], .50)

    def test_verified_new_cfb_starter_receives_conservative_cap(self) -> None:
        player = Player(
            "new", "New Starter", Position.WR, (Position.WR, Position.FLEX),
            5000, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.CFB
        )
        projection = Projection("New Starter", "AAA", 12, platform_id="new", floor=6)
        context = PlayerContext("new", 1, None, None, True, 12)

        limits = suggest_player_exposure_limits(slate, (projection,), (context,))

        self.assertEqual(limits["new"], .34)

    def test_low_confidence_player_receives_strict_exposure_cap(self) -> None:
        player = Player(
            "uncertain", "Uncertain Receiver", Position.WR,
            (Position.WR, Position.FLEX), 5000, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.CFB
        )
        projection = Projection(
            player.name, player.team, 14, platform_id=player.platform_id,
            floor=7, bust_probability=.20, confidence_score=35,
            confidence_tier="Low",
        )

        limits = suggest_player_exposure_limits(slate, (projection,))

        self.assertEqual(limits[player.platform_id], .25)

    def test_excludes_extreme_zero_floor_showdown_punt_by_default(self) -> None:
        player = Player(
            "punt", "Zero Floor Receiver", Position.WR,
            (Position.WR, Position.FLEX), 1000, "LA", "BUF", "BUF@LA",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 4.4, platform_id=player.platform_id,
            floor=0, ceiling=10, p10=0, p25=0, p75=4.4, p90=10,
            bust_probability=.72,
        )
        context = PlayerContext("punt", 3, None, None, True)

        suggestions = suggest_default_excluded_player_ids(
            slate, (projection,), (context,)
        )

        self.assertIn(player.platform_id, suggestions)

    def test_keeps_showdown_punt_with_demonstrated_floor(self) -> None:
        player = Player(
            "punt", "Useful Punt", Position.RB,
            (Position.RB, Position.FLEX), 2000, "BUF", "LA", "BUF@LA",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 4.5, platform_id=player.platform_id,
            floor=2.5, ceiling=8, p10=2, p25=2.5, p75=6, p90=8,
            bust_probability=.10,
        )
        context = PlayerContext("punt", 3, None, None, True)

        suggestions = suggest_default_excluded_player_ids(
            slate, (projection,), (context,)
        )

        self.assertNotIn(player.platform_id, suggestions)

    def test_excludes_near_zero_role_punt_without_depth_chart_match(self) -> None:
        player = Player(
            "unknown-punt", "Unmatched Reserve", Position.WR,
            (Position.WR, Position.FLEX), 200, "DEN", "SEA", "SEA@DEN",
        )
        slate = Slate(
            Platform.FANDUEL, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 0.4, platform_id=player.platform_id,
            floor=0.02, ceiling=2.4, p10=0, p25=0.03, p75=1.2, p90=2.4,
            bust_probability=.50,
        )

        suggestions = suggest_default_excluded_player_ids(slate, (projection,))

        self.assertIn(player.platform_id, suggestions)

    def test_keeps_low_cost_punt_with_a_usable_median(self) -> None:
        player = Player(
            "dart", "Usable Dart", Position.WR,
            (Position.WR, Position.FLEX), 1000, "DEN", "SEA", "SEA@DEN",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 2.5, platform_id=player.platform_id,
            floor=0, ceiling=9, p10=0, p25=0, p75=5, p90=9,
            bust_probability=.60,
        )

        suggestions = suggest_default_excluded_player_ids(slate, (projection,))

        self.assertNotIn(player.platform_id, suggestions)

    def test_nfl_high_bust_skill_player_is_suggested_max_once(self) -> None:
        player = Player(
            "fragile", "Fragile Tight End", Position.TE,
            (Position.TE, Position.FLEX), 3500, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.NFL
        )

        suggestions = suggest_max_once_player_ids(slate, (
            Projection(
                player.name, player.team, 7.5, platform_id=player.platform_id,
                ceiling=18, bust_probability=.5,
            ),
        ))

        self.assertIn(player.platform_id, suggestions)

    def test_nfl_high_bust_signal_does_not_limit_strong_tight_end(self) -> None:
        player = Player(
            "starter", "Starting Tight End", Position.TE,
            (Position.TE, Position.FLEX), 6500, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.NFL
        )

        suggestions = suggest_max_once_player_ids(slate, (
            Projection(
                player.name, player.team, 14, platform_id=player.platform_id,
                floor=5, ceiling=25, bust_probability=.5,
            ),
        ))

        self.assertNotIn(player.platform_id, suggestions)

    def test_stable_slot_receiver_is_not_limited_by_flat_depth_number(self) -> None:
        player = Player(
            "slot", "Starting Slot Receiver", Position.WR,
            (Position.WR, Position.FLEX), 4200, "WAS", "SF", "WAS@SF",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 8.6, platform_id=player.platform_id,
            floor=6.0, ceiling=14.5, bust_probability=.20,
            opportunity_stability=1.0,
        )
        context = PlayerContext("slot", 3, None, None, True)

        suggestions = suggest_max_once_player_ids(
            slate, (projection,), (context,)
        )

        self.assertNotIn(player.platform_id, suggestions)

    def test_unstable_deep_receiver_remains_max_once(self) -> None:
        player = Player(
            "reserve", "Reserve Receiver", Position.WR,
            (Position.WR, Position.FLEX), 3200, "WAS", "SF", "WAS@SF",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test",
            Sport.NFL,
        )
        projection = Projection(
            player.name, player.team, 5.8, platform_id=player.platform_id,
            floor=1.9, ceiling=12.5, bust_probability=.38,
            opportunity_stability=.55,
        )
        context = PlayerContext("reserve", 4, None, None, True)

        suggestions = suggest_max_once_player_ids(
            slate, (projection,), (context,)
        )

        self.assertIn(player.platform_id, suggestions)

    def test_cfb_fragile_skill_player_is_suggested_max_once(self) -> None:
        player = Player(
            "fragile", "Fragile Receiver", Position.WR,
            (Position.WR, Position.FLEX), 4000, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.CFB
        )
        suggestions = suggest_max_once_player_ids(slate, (
            Projection(
                player.name, player.team, 11, platform_id=player.platform_id,
                floor=2, ceiling=25, bust_probability=.5,
            ),
        ))
        self.assertIn(player.platform_id, suggestions)

    def test_cfb_expensive_high_bust_player_is_suggested_max_once(self) -> None:
        player = Player(
            "volatile", "Volatile Star", Position.RB,
            (Position.RB, Position.FLEX), 9000, "AAA", "BBB", "AAA@BBB",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.CLASSIC, (player,), "test", Sport.CFB
        )
        suggestions = suggest_max_once_player_ids(slate, (
            Projection(
                player.name, player.team, 40, platform_id=player.platform_id,
                floor=20, ceiling=55, bust_probability=.45,
            ),
        ))
        self.assertIn(player.platform_id, suggestions)

    def test_only_suggests_usable_players_with_low_historical_floors(self) -> None:
        slate = import_salary_csv(ROOT / "samples" / "DKSalaries.csv")
        low_projection, low_floor, stable = slate.players[:3]
        projections = (
            Projection(
                low_projection.name,
                low_projection.team,
                1.5,
                platform_id=low_projection.platform_id,
            ),
            Projection(
                low_floor.name,
                low_floor.team,
                8,
                platform_id=low_floor.platform_id,
                floor=0.5,
                ceiling=20,
            ),
            Projection(
                stable.name,
                stable.team,
                12,
                platform_id=stable.platform_id,
                floor=5,
                ceiling=20,
            ),
        )

        suggestions = suggest_max_once_player_ids(slate, projections)

        self.assertNotIn(low_projection.platform_id, suggestions)
        self.assertIn(low_floor.platform_id, suggestions)
        self.assertNotIn(stable.platform_id, suggestions)

    def test_suggests_unavailable_players_and_clear_backup_quarterbacks(self) -> None:
        players = (
            Player("starter", "Starter", Position.QB, (Position.QB,), 11000, "DAL", "TB", "DAL@TB"),
            Player("backup", "Backup", Position.QB, (Position.QB,), 1000, "DAL", "TB", "DAL@TB"),
            Player("other", "Other starter", Position.QB, (Position.QB,), 10000, "TB", "DAL", "DAL@TB"),
            Player("out", "Inactive", Position.WR, (Position.WR, Position.FLEX), 5000, "DAL", "TB", "DAL@TB", status="OUT"),
        )
        slate = Slate(Platform.FANDUEL, ContestFormat.SINGLE_GAME, players, "test")
        projections = (
            Projection("Starter", "DAL", 20, platform_id="starter"),
            Projection("Backup", "DAL", 5, platform_id="backup"),
            Projection("Other starter", "TB", 18, platform_id="other"),
            Projection("Inactive", "DAL", 10, platform_id="out"),
        )

        suggestions = suggest_default_excluded_player_ids(slate, projections)

        self.assertIn("backup", suggestions)
        self.assertIn("out", suggestions)
        self.assertNotIn("starter", suggestions)
        self.assertNotIn("other", suggestions)

    def test_excludes_unverified_showdown_reserve_with_no_current_role(self) -> None:
        player = Player(
            "reserve", "Practice Squad Receiver", Position.WR,
            (Position.WR, Position.FLEX), 200, "PIT", "NO", "PIT@NO",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, 4.3, platform_id=player.platform_id,
            p25=1.0, bust_probability=.67,
        )
        context = PlayerContext("reserve", None, None, None, True)

        suggestions = suggest_default_excluded_player_ids(
            slate, (projection,), (context,)
        )

        self.assertEqual(suggestions, frozenset({"reserve"}))

    def test_keeps_verified_depth_player_available_but_max_once(self) -> None:
        player = Player(
            "depth-te", "Verified depth tight end", Position.TE,
            (Position.TE, Position.FLEX), 200, "HOU", "IND", "IND@HOU",
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, (player,), "test"
        )
        projection = Projection(
            player.name, player.team, .52, platform_id=player.platform_id,
            floor=0, ceiling=4, p10=0, p25=0, p75=.94, p90=4,
            bust_probability=.65, opportunity_stability=0,
        )
        context = PlayerContext("depth-te", 4, None, None, True)

        self.assertNotIn(
            player.platform_id,
            suggest_default_excluded_player_ids(slate, (projection,), (context,)),
        )
        self.assertIn(
            player.platform_id,
            suggest_max_once_player_ids(slate, (projection,), (context,)),
        )

    def test_excludes_unconfirmed_second_kicker(self) -> None:
        players = (
            Player("starter-k", "Current Kicker", Position.K, (Position.K,), 4600, "NO", "PIT", "PIT@NO"),
            Player("dev-k", "Development Kicker", Position.K, (Position.K,), 4600, "NO", "PIT", "PIT@NO"),
        )
        slate = Slate(
            Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, players, "test"
        )
        projections = (
            Projection("Current Kicker", "NO", 8, platform_id="starter-k"),
            Projection("Development Kicker", "NO", 10, platform_id="dev-k"),
        )
        contexts = (
            PlayerContext(
                "starter-k", 1, None, "Full Participation", True,
                injury_reported=True,
            ),
            PlayerContext("dev-k", 1, None, None, True),
        )

        suggestions = suggest_default_excluded_player_ids(
            slate, projections, contexts
        )

        self.assertEqual(suggestions, frozenset({"dev-k"}))

    def test_keeps_viable_second_quarterback_and_replacement_for_out_starter(self) -> None:
        players = (
            Player("out-starter", "Out starter", Position.QB, (Position.QB,), 11000, "DAL", "TB", "DAL@TB", status="O"),
            Player("replacement", "Replacement", Position.QB, (Position.QB,), 7000, "DAL", "TB", "DAL@TB"),
            Player("package", "Package QB", Position.QB, (Position.QB,), 6000, "TB", "DAL", "DAL@TB"),
            Player("starter", "Starter", Position.QB, (Position.QB,), 9000, "TB", "DAL", "DAL@TB"),
        )
        slate = Slate(Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, players, "test")
        projections = (
            Projection("Out starter", "DAL", 20, platform_id="out-starter"),
            Projection("Replacement", "DAL", 15, platform_id="replacement"),
            Projection("Package QB", "TB", 12, platform_id="package"),
            Projection("Starter", "TB", 16, platform_id="starter"),
        )

        suggestions = suggest_default_excluded_player_ids(slate, projections)

        self.assertIn("out-starter", suggestions)
        self.assertNotIn("replacement", suggestions)
        self.assertNotIn("package", suggestions)

    def test_does_not_exclude_qb2_when_depth_chart_qb1_is_out(self) -> None:
        players = (
            Player(
                "out-starter", "Out starter", Position.QB, (Position.QB,),
                11000, "BAL", "ATL", "BAL@ATL", status="OUT",
            ),
            Player(
                "replacement", "Replacement", Position.QB, (Position.QB,),
                8800, "BAL", "ATL", "BAL@ATL",
            ),
        )
        slate = Slate(Platform.DRAFTKINGS, ContestFormat.SINGLE_GAME, players, "test")
        projections = (
            Projection("Out starter", "BAL", 20, platform_id="out-starter"),
            Projection("Replacement", "BAL", 5, platform_id="replacement"),
        )
        contexts = (
            PlayerContext("out-starter", 1, "OUT", None, False),
            PlayerContext("replacement", 2, None, None, True),
        )

        suggestions = suggest_default_excluded_player_ids(
            slate, projections, contexts
        )

        self.assertIn("out-starter", suggestions)
        self.assertNotIn("replacement", suggestions)


if __name__ == "__main__":
    unittest.main()
