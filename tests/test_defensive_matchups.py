from __future__ import annotations

from dfs_optimizer.models import (
    ContestFormat, Platform, Player, Position, Projection, Slate, Sport,
)
from dfs_optimizer.services.defensive_matchups import (
    CornerbackProfile, apply_receiver_matchup_context,
)
from dfs_optimizer.services.player_context import PlayerContext
from dfs_optimizer.data_sources.nfl_wr_cb_matchups import WRCornerMatchup


def _slate() -> Slate:
    return Slate(
        Platform.DRAFTKINGS,
        ContestFormat.SINGLE_GAME,
        (
            Player("wr", "Example Receiver", Position.WR, (Position.WR,), 8000,
                   "NYG", "WAS", "NYG@WAS"),
            Player("rb", "Example Back", Position.RB, (Position.RB,), 7000,
                   "NYG", "WAS", "NYG@WAS"),
        ),
        "salary.csv",
        Sport.NFL,
    )


def test_unavailable_starting_corner_boosts_receiver_but_not_running_back() -> None:
    projections = (
        Projection("Example Receiver", "NYG", 10, "wr", floor=5, ceiling=20,
                   p10=2, p25=6, p75=14, p90=24),
        Projection("Example Back", "NYG", 12, "rb", floor=6, ceiling=22,
                   p10=3, p25=7, p75=16, p90=25),
    )
    profiles = (
        CornerbackProfile("WAS", "Starting Corner", "RCB", 1, .9, .88,
                          "Out", False),
    )

    adjusted, details = apply_receiver_matchup_context(_slate(), projections, profiles)

    assert adjusted[0].projected_points == 10.2
    assert adjusted[0].ceiling == 21
    assert adjusted[1] == projections[1]
    assert details[0].shadow_assignment == "unknown"


def test_healthy_corner_does_not_create_a_shutdown_penalty() -> None:
    projections = (Projection("Example Receiver", "NYG", 10, "wr"),)
    profiles = (
        CornerbackProfile("WAS", "Healthy Corner", "LCB", 1, 1.0, .95,
                          None, True),
    )

    adjusted, details = apply_receiver_matchup_context(_slate(), projections, profiles)

    assert adjusted == projections
    assert details == ()


def test_slot_receiver_only_uses_nickel_absence_when_alignment_is_known() -> None:
    projections = (Projection("Example Receiver", "NYG", 10, "wr"),)
    profiles = (
        CornerbackProfile("WAS", "Outside Corner", "LCB", 1, .9, .9, "Out", False),
        CornerbackProfile("WAS", "Nickel Corner", "NB", 1, .9, .9, None, True),
    )
    contexts = (PlayerContext("wr", 1, None, None, None, alignment="SLOT"),)

    adjusted, details = apply_receiver_matchup_context(
        _slate(), projections, profiles, contexts
    )

    assert adjusted == projections
    assert details == ()


def test_records_published_shadow_without_inventing_projection_change() -> None:
    projections = (Projection("Example Receiver", "NYG", 10, "wr"),)
    matchup = WRCornerMatchup(
        10, "NYG", "Example Receiver", "R", 20, 20, 60,
        "WAS", "Traveling Corner", "L", 10, 5, 85, 40, 0.01, -0.02, True,
    )

    adjusted, details = apply_receiver_matchup_context(
        _slate(), projections, (), (), (matchup,)
    )

    assert adjusted == projections
    assert details[0].shadow_assignment == "Traveling Corner"
    assert details[0].median_multiplier == 1.0
