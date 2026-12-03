from __future__ import annotations

from dfs_optimizer.models import ContestFormat, Platform, Position, Projection, Slate, Sport
from dfs_optimizer.projections.historical_ranges import RETURNING_RECEIVER_COMPETITION
from .player_context import PlayerContext
from .opportunity import apply_opportunity_risk


UNAVAILABLE_STATUSES = frozenset({"IR", "O", "OUT"})


def recommended_cfb_maximum_fragile_players(platform: Platform) -> int:
    """Return a GPP-appropriate volatility allowance for CFB Classic.

    Fragile is an exposure signal, not an unavailable-player designation. The
    Week 10 top-one-percent fields averaged 3.77 such players on DraftKings and
    1.54 on FanDuel; a universal one-player limit excluded nearly every strong
    DK construction and more than half of the strongest FD constructions.
    """
    return 4 if platform == Platform.DRAFTKINGS else 2


def recommended_cfb_minimum_projection_ratio(
    platform: Platform, lineup_count: int,
) -> float:
    """Protect median quality without excluding ceiling-driven CFB lineups."""
    if lineup_count == 2:
        # FD's Week 10 top-one-percent median was about 70% of the optimizer's
        # maximum median projection, while its modeled ceilings remained viable.
        return .70 if platform == Platform.FANDUEL else .85
    if lineup_count == 3:
        # FanDuel's seven-player roster makes a 25% median-quality sacrifice
        # too costly: the third lineup can otherwise become a collection of
        # salary-release plays with little realistic ceiling. DK retains the
        # broader allowance supported by its larger, more flexible roster.
        return .80 if platform == Platform.FANDUEL else .75
    return 0


def suggest_nfl_classic_downside_player_ids(
    slate: Slate,
    projections: tuple[Projection, ...],
    opportunity_assessments=(),
) -> frozenset[str]:
    """Identify individually viable NFL values that should not cluster.

    These players remain selectable.  The Classic optimizer uses the set as a
    lineup-level concentration control so a diversified portfolio cannot turn
    one entry into several simultaneous low-floor bets merely to satisfy
    uniqueness. The optimizer permits two because retrospective NFL Classic
    winners in the saved sample sometimes used a pair of volatile values, but
    it prevents a third from compounding that risk. Expensive stars and players
    with a median of 15+ points are deliberately outside this rule.
    """
    if slate.sport != Sport.NFL or slate.contest_format != ContestFormat.CLASSIC:
        return frozenset()
    players = {player.platform_id: player for player in slate.players}
    assessment_by_id = {
        item.platform_id: item for item in opportunity_assessments
    }
    result = set()
    for projection in projections:
        player_id = projection.platform_id or ""
        player = players.get(player_id)
        if (
            player is None
            or player.primary_position not in {Position.RB, Position.WR, Position.TE}
            or projection.projected_points >= 15
        ):
            continue
        assessment = assessment_by_id.get(player_id)
        floor_ratio = (
            projection.floor / projection.projected_points
            if projection.floor is not None and projection.projected_points > 0
            else None
        )
        if (
            (projection.bust_probability or 0) >= .45
            or (floor_ratio is not None and floor_ratio <= .25)
            or (assessment is not None and assessment.tier in {"Watch", "Fragile"})
        ):
            result.add(player_id)
    return frozenset(result)


def suggest_secondary_role_player_ids(
    slate: Slate,
    contexts: tuple[PlayerContext, ...],
) -> frozenset[str]:
    """Identify current depth roles that can compound risk within one lineup.

    WR2 is a normal starting role in modern offenses. RB2 and TE2 are more
    commonly contingent roles, while WR3+ is more package-dependent. Explicit
    expanded-role news is the escape hatch for a genuine pre-lock promotion.
    """
    if slate.sport != Sport.NFL or slate.contest_format != ContestFormat.CLASSIC:
        return frozenset()
    context_by_id = {item.platform_id: item for item in contexts}
    result = set()
    for player in slate.players:
        context = context_by_id.get(player.platform_id)
        if context is None or context.depth_chart_position is None:
            continue
        if (context.expected_role or "").strip().casefold() == "expanded":
            continue
        depth = context.depth_chart_position
        if (
            player.primary_position in {Position.RB, Position.TE} and depth >= 2
        ) or (player.primary_position == Position.WR and depth >= 3):
            result.add(player.platform_id)
    return frozenset(result)


def trusted_showdown_core_ids(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...] = (),
    opportunity_assessments=(),
) -> frozenset[str]:
    """Return players safe to exceed a normal Showdown portfolio cap.

    Quarterbacks need a Strong current-opportunity grade. Skill players also
    need stable recent usage or an explicit normal/expanded pre-lock report.
    This prevents an injury returner with an old productive sample—or a
    volatile promoted reserve—from becoming a universal core merely because a
    small player pool forced the optimizer to relax its global exposure cap.
    """
    if slate.contest_format != ContestFormat.SINGLE_GAME:
        return frozenset()
    assessments = {
        item.platform_id: item for item in opportunity_assessments
    }
    context_by_id = {item.platform_id: item for item in contexts}
    players = {item.platform_id: item for item in slate.players}
    trusted = set()
    projection_by_id = {
        item.platform_id: item for item in projections if item.platform_id
    }
    for projection in projections:
        player_id = projection.platform_id or ""
        player = players.get(player_id)
        assessment = assessments.get(player_id)
        if (
            player is None
            or assessment is None
            or assessment.tier != "Strong"
            or (projection.bust_probability or 0) >= .45
        ):
            continue
        context = context_by_id.get(player_id)
        status = (
            (context.injury_status if context else None) or player.status or ""
        ).strip().upper()
        practice = (
            (context.practice_participation if context else None) or ""
        ).strip().upper()
        # These players may remain selectable, but uncertainty this close to
        # lock must never be used to justify a three-of-three exposure override.
        if status in {"Q", "QUESTIONABLE", "D", "DOUBTFUL", "O", "OUT", "IR"}:
            continue
        if practice in {"DNP", "DID NOT PARTICIPATE"}:
            continue
        expected_role = (
            (context.expected_role or "").strip().casefold()
            if context else ""
        )
        if (
            player.primary_position == Position.QB
            or (projection.opportunity_stability or 0) >= .70
            or expected_role in {"expanded", "normal"}
        ):
            trusted.add(player_id)

    # A small Showdown portfolio should be allowed to retain its very best
    # verified core without turning every stable starter into a universal
    # play. Keep at most the highest-projected trusted quarterback and the
    # highest-projected trusted non-quarterback.
    trusted_qbs = [
        player_id for player_id in trusted
        if players[player_id].primary_position == Position.QB
    ]
    trusted_skill = [
        player_id for player_id in trusted
        if players[player_id].primary_position != Position.QB
    ]

    def strongest(player_ids):
        return max(
            player_ids,
            key=lambda player_id: projection_by_id[player_id].projected_points,
            default=None,
        )

    selected = {
        player_id
        for player_id in (strongest(trusted_qbs), strongest(trusted_skill))
        if player_id is not None
    }
    return frozenset(selected)


def suggest_player_exposure_limits(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...] = (),
    opportunity_assessments=(),
) -> dict[str, float]:
    """Return portfolio-size-aware caps for volatile CFB Classic players.

    The fractions are converted to integer appearance limits by the optimizer,
    so a 50% cap permits one appearance in a three-lineup portfolio, five in
    ten, and ten in twenty. Stronger availability or role concerns receive a
    25% cap. Definitively unavailable players are handled by default excludes.
    """
    if slate.contest_format != ContestFormat.CLASSIC:
        return {}
    if slate.sport == Sport.NFL:
        assessments = tuple(opportunity_assessments)
        if not assessments:
            _, assessments = apply_opportunity_risk(slate, projections, contexts)
        projection_by_id = {
            item.platform_id: item for item in projections if item.platform_id
        }
        limits = {}
        for item in assessments:
            projection = projection_by_id.get(item.platform_id)
            limit = (
                .34 if item.tier == "Fragile"
                else .50 if item.tier == "Watch"
                else None
            )
            if projection is not None and (projection.bust_probability or 0) >= .45:
                limit = min(limit or 1.0, .34)
            if limit is not None:
                limits[item.platform_id] = limit
        context_by_id = {item.platform_id: item for item in contexts}
        for player in slate.players:
            if player.primary_position not in {Position.RB, Position.WR, Position.TE}:
                continue
            projection = projection_by_id.get(player.platform_id)
            if projection is not None and any(
                reason.startswith(RETURNING_RECEIVER_COMPETITION)
                for reason in projection.confidence_reasons
            ):
                limits[player.platform_id] = min(limits.get(player.platform_id, 1.0), .50)
            context = context_by_id.get(player.platform_id)
            if context is None:
                continue
            status = (
                context.injury_status or player.status or ""
            ).strip().upper()
            expected_role = (context.expected_role or "").strip().casefold()
            practice = (context.practice_participation or "").strip().upper()
            expanded_and_full = expected_role == "expanded" and practice in {
                "FP", "FULL", "FULL PARTICIPATION", "FULL PARTICIPATION IN PRACTICE",
            }
            depth = context.depth_chart_position
            context_limit = None
            if status in {"D", "DOUBTFUL"}:
                context_limit = .25
            elif status in {"Q", "QUESTIONABLE"} and not expanded_and_full:
                context_limit = .34
            if (
                player.primary_position == Position.RB
                and depth is not None
                and depth >= 2
                and expected_role != "expanded"
            ):
                context_limit = min(context_limit or 1.0, .50)
            if context_limit is not None:
                limits[player.platform_id] = min(
                    limits.get(player.platform_id, 1.0), context_limit
                )
        return limits
    if slate.sport != Sport.CFB:
        return {}
    assessment_by_id = {
        item.platform_id: item for item in opportunity_assessments
    }
    projection_by_id = {
        item.platform_id: item for item in projections if item.platform_id
    }
    context_by_id = {item.platform_id: item for item in contexts}
    limits: dict[str, float] = {}
    for player in slate.players:
        if player.primary_position not in {Position.RB, Position.WR, Position.TE}:
            continue
        projection = projection_by_id.get(player.platform_id)
        if projection is None:
            continue
        context = context_by_id.get(player.platform_id)
        status = (
            (context.injury_status if context else None) or player.status or ""
        ).strip().upper()
        depth = context.depth_chart_position if context else None
        expected_role = (
            (context.expected_role or "").strip().casefold() if context else ""
        )
        practice = (
            (context.practice_participation or "").strip().upper()
            if context else ""
        )
        expanded_and_full = expected_role == "expanded" and practice in {
            "FP", "FULL", "FULL PARTICIPATION", "FULL PARTICIPATION IN PRACTICE",
        }
        limit: float | None = None
        if status in {"DOUBTFUL", "D"} or (depth is not None and depth >= 3):
            limit = .25
        elif (status in {"QUESTIONABLE", "Q"} and not expanded_and_full) or (
            player.primary_position == Position.TE
            and depth is not None
            and depth >= 2
        ):
            limit = .34
        if (
            player.primary_position == Position.RB
            and depth is not None
            and depth >= 2
            and expected_role != "expanded"
        ):
            # A productive RB2 can be excellent tournament value, but old
            # production alone cannot justify full-portfolio exposure while a
            # healthy RB1 remains ahead of him. Explicit expanded-role news is
            # the escape hatch for a real pre-lock hierarchy change.
            limit = min(limit or 1, .50)
        if (projection.bust_probability or 0) >= .55:
            limit = min(limit or 1, .34)
        elif (projection.bust_probability or 0) >= .44:
            limit = min(limit or 1, .50)
        if (
            projection.floor is not None
            and projection.projected_points > 0
            and projection.floor <= projection.projected_points * .20
        ):
            limit = min(limit or 1, .34)
        if context and context.verified_projection is not None:
            limit = min(limit or 1, .34)
        if projection.confidence_score is not None:
            if projection.confidence_score < 40:
                limit = min(limit or 1, .25)
            elif projection.confidence_score < 55:
                limit = min(limit or 1, .34)
            elif projection.confidence_score < 75:
                # A medium-confidence CFB skill player may remain a useful
                # tournament option, but should not repeatedly occupy a
                # three-lineup portfolio merely because an old ceiling game
                # survives in the distribution.
                limit = min(limit or 1, .50)
        assessment = assessment_by_id.get(player.platform_id)
        assessment_reasons = set(assessment.reasons) if assessment else set()
        if "sharp recent usage or snap-share decline" in assessment_reasons:
            limit = min(limit or 1, .25)
        elif "meaningful recent opportunity decline" in assessment_reasons:
            limit = min(limit or 1, .34)
        elif "uneven recent opportunity" in assessment_reasons:
            # A nominal starter with an unstable weekly workload should not
            # occupy two entries in a three-lineup CFB portfolio solely on the
            # strength of a season average.
            limit = min(limit or 1, .50)
        if limit is not None:
            limits[player.platform_id] = limit
    return limits


def suggest_default_excluded_player_ids(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...] = (),
) -> frozenset[str]:
    """Suggest players who should not enter a lineup without an override.

    Definitively unavailable players are always suggested. A quarterback is
    also suggested when another available QB on the same team has both a
    materially stronger projection and salary signal. This prevents prior
    spot-start production from making a current backup look like cheap value.
    """
    by_id = {
        projection.platform_id: projection
        for projection in projections
        if projection.platform_id
    }
    unavailable = {
        player.platform_id
        for player in slate.players
        if (player.status or "").strip().upper() in UNAVAILABLE_STATUSES
    }
    context_by_id = {item.platform_id: item for item in contexts}
    unavailable.update(
        player.platform_id
        for player in slate.players
        if (context := context_by_id.get(player.platform_id)) is not None
        and (
            context.active is False
            or (context.injury_status or "").strip().upper()
            in {"IR", "O", "OUT", "INJURED RESERVE"}
        )
    )
    quarterbacks_by_team: dict[str, list] = {}
    for player in slate.players:
        if (
            player.primary_position == Position.QB
            and player.platform_id in by_id
            and player.platform_id not in unavailable
        ):
            quarterbacks_by_team.setdefault(player.team, []).append(player)

    backups: set[str] = set()
    for quarterbacks in quarterbacks_by_team.values():
        if len(quarterbacks) < 2:
            continue
        starter = max(
            quarterbacks,
            key=lambda player: (
                by_id[player.platform_id].projected_points,
                player.salary,
            ),
        )
        starter_projection = by_id[starter.platform_id].projected_points
        if starter_projection < 8:
            continue
        for quarterback in quarterbacks:
            if quarterback.platform_id == starter.platform_id:
                continue
            projection_ratio = (
                by_id[quarterback.platform_id].projected_points / starter_projection
            )
            salary_ratio = quarterback.salary / starter.salary
            if projection_ratio < .65 and salary_ratio < .80:
                backups.add(quarterback.platform_id)

    for team, quarterbacks in quarterbacks_by_team.items():
        has_available_qb1 = any(
            context_by_id.get(player.platform_id)
            and context_by_id[player.platform_id].depth_chart_position == 1
            and player.platform_id not in unavailable
            for player in quarterbacks
        )
        if has_available_qb1:
            backups.update(
                player.platform_id
                for player in quarterbacks
                if context_by_id.get(player.platform_id)
                and (context_by_id[player.platform_id].depth_chart_position or 1) > 1
                and (context_by_id[player.platform_id].expected_role or "")
                .strip().casefold() not in {"expanded", "normal"}
            )

    extreme_showdown_punts: set[str] = set()
    if slate.contest_format == ContestFormat.SINGLE_GAME:
        extreme_showdown_punts.update(
            player.platform_id
            for player in slate.players
            if player.primary_position in {Position.RB, Position.WR, Position.TE}
            and (projection := by_id.get(player.platform_id)) is not None
            and projection.projected_points < 5
            and projection.floor is not None
            and projection.floor <= .5
            and projection.p25 is not None
            and projection.p25 <= .5
            and (
                (
                    (projection.bust_probability or 0) >= .70
                    and (context := context_by_id.get(player.platform_id)) is not None
                    and (context.depth_chart_position or 0) >= 3
                )
                or (
                    # A sub-1.5 median with no meaningful lower-quartile
                    # outcome is a no-role profile even when the external
                    # depth chart does not match the player. This catches
                    # practice-squad and deep-reserve darts without removing
                    # demonstrated salary-relief options.
                    projection.projected_points < 1.5
                    and (projection.bust_probability or 0) >= .50
                    and (
                        (context := context_by_id.get(player.platform_id)) is None
                        or context.depth_chart_position is None
                    )
                )
            )
        )

    # Sleeper's ``active`` field means that a player is associated with a
    # team; it is not proof of a 53-man or game-day roster spot.  A cheap,
    # low-floor Showdown skill player who is absent from both depth and injury
    # feeds is treated as a reserve until a current role is explicitly
    # confirmed.  This catches practice-squad darts without blocking a
    # promoted player whose role was supplied through the pre-lock report.
    unverified_showdown_reserves: set[str] = set()
    if slate.contest_format == ContestFormat.SINGLE_GAME:
        unverified_showdown_reserves.update(
            player.platform_id
            for player in slate.players
            if player.primary_position in {Position.RB, Position.WR, Position.TE}
            and (projection := by_id.get(player.platform_id)) is not None
            and projection.projected_points < 6
            and (projection.p25 is None or projection.p25 <= 1.5)
            and (projection.bust_probability or 0) >= .60
            and (context := context_by_id.get(player.platform_id)) is not None
            and context.depth_chart_position is None
            and not context.injury_reported
            and (context.expected_role or "").strip().casefold()
            not in {"expanded", "normal"}
        )

    # Salary files can retain players who are only associated with a team in
    # Sleeper (including practice-squad players). In Classic, stale historical
    # production can make those players look like viable salary relief. Treat
    # a sub-10-point skill player as unavailable when every current-role signal
    # is absent: no depth rank, no injury/practice report, no recent opportunity
    # stability, and no explicit normal/expanded role confirmation.
    unverified_classic_reserves: set[str] = set()
    if slate.sport == Sport.NFL and slate.contest_format == ContestFormat.CLASSIC:
        unverified_classic_reserves.update(
            player.platform_id
            for player in slate.players
            if player.primary_position in {Position.RB, Position.WR, Position.TE}
            and (projection := by_id.get(player.platform_id)) is not None
            and projection.projected_points < 10
            and projection.opportunity_stability is None
            and (context := context_by_id.get(player.platform_id)) is not None
            and context.depth_chart_position is None
            and not context.injury_reported
            and not (context.practice_participation or "").strip()
            and (context.expected_role or "").strip().casefold()
            not in {"expanded", "normal"}
        )

    # When two kickers from the same team appear in a salary file, current
    # injury/practice reporting is a useful game-week roster confirmation.
    # Exclude the unconfirmed alternative rather than allowing old kicking
    # stats to make a development/practice-squad kicker look like value.
    unconfirmed_kickers: set[str] = set()
    if slate.contest_format == ContestFormat.SINGLE_GAME:
        kickers_by_team: dict[str, list] = {}
        for player in slate.players:
            if player.primary_position == Position.K:
                kickers_by_team.setdefault(player.team, []).append(player)
        for kickers in kickers_by_team.values():
            confirmed = {
                player.platform_id
                for player in kickers
                if (context := context_by_id.get(player.platform_id)) is not None
                and context.injury_reported
                and context.active is not False
            }
            if len(confirmed) == 1:
                unconfirmed_kickers.update(
                    player.platform_id
                    for player in kickers
                    if player.platform_id not in confirmed
                    and (
                        (context_by_id.get(player.platform_id) is None)
                        or (
                            context_by_id[player.platform_id].expected_role or ""
                        ).strip().casefold() not in {"expanded", "normal"}
                    )
                )

    cfb_reserves = {
        player.platform_id
        for player in slate.players
        if slate.sport == Sport.CFB
        and player.primary_position in {Position.QB, Position.RB, Position.WR, Position.TE}
        and (context := context_by_id.get(player.platform_id)) is not None
        and (context.depth_chart_position or 0) >= 90
        and (context.expected_role or "").strip().casefold()
        not in {"expanded", "normal"}
    }

    return frozenset(
        unavailable
        | backups
        | extreme_showdown_punts
        | unverified_showdown_reserves
        | unverified_classic_reserves
        | unconfirmed_kickers
        | cfb_reserves
    )


def suggest_max_once_player_ids(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...] = (),
) -> frozenset[str]:
    """Identify fragile values that should not become a multi-lineup core.

    This is deliberately conservative: a player is suggested when a historical
    floor near zero is paired with a usable but sub-10-point median, or when an
    NFL skill player has both a sub-10-point median and a high modeled bust
    probability. Projections without either risk signal remain available.
    Users can remove any suggestion in the builder.
    """
    by_id = {
        projection.platform_id: projection
        for projection in projections
        if projection.platform_id
    }
    suggestions = {
        player.platform_id
        for player in slate.players
        if (projection := by_id.get(player.platform_id)) is not None
        and projection.floor is not None
        and projection.floor <= 1
        and 2 <= projection.projected_points < 10
    }
    if slate.sport == Sport.NFL:
        suggestions.update(
            player.platform_id
            for player in slate.players
            if player.primary_position in {Position.RB, Position.WR, Position.TE}
            and (projection := by_id.get(player.platform_id)) is not None
            and 2 <= projection.projected_points < 10
            and (projection.bust_probability or 0) >= .45
        )
    if slate.sport == Sport.CFB:
        suggestions.update(
            player.platform_id
            for player in slate.players
            if player.primary_position in {Position.RB, Position.WR, Position.TE}
            and (projection := by_id.get(player.platform_id)) is not None
            and (
                (projection.bust_probability or 0) >= .44
                or (
                    projection.projected_points < 15
                    and (projection.bust_probability or 0) >= .42
                )
                or (
                    projection.projected_points < 15
                    and projection.floor is not None
                    and projection.floor <= projection.projected_points * .25
                )
            )
        )
    context_by_id = {item.platform_id: item for item in contexts}
    suggestions.update(
        player.platform_id
        for player in slate.players
        if player.primary_position in {Position.RB, Position.WR, Position.TE}
        and (context := context_by_id.get(player.platform_id)) is not None
        and (context.expected_role or "").strip().casefold()
        not in {"expanded", "normal"}
        and (
            (player.primary_position == Position.TE and (context.depth_chart_position or 0) >= 2)
            or (context.depth_chart_position or 0) >= 3
        )
        and (projection := by_id.get(player.platform_id)) is not None
        and projection.projected_points < 12
        and (
            (projection.opportunity_stability or 0) < .70
            or (projection.bust_probability or 0) >= .35
            or projection.floor is None
            or projection.floor <= projection.projected_points * .40
        )
    )
    return frozenset(suggestions)
