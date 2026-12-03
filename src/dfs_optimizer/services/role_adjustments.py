from __future__ import annotations

from dataclasses import dataclass, replace

from dfs_optimizer.models import ContestFormat, Player, Position, Projection, Slate, Sport
from dfs_optimizer.projections.historical_ranges import RETURNING_RECEIVER_COMPETITION

from .player_context import PlayerContext


ROLE_ADJUSTMENT_MODEL_VERSION = "current-role-v3"
# Versioned symbol intentionally changes when a running Streamlit process must
# reload this dependency instead of retaining the previous implementation.
ROLE_ADJUSTMENT_MODEL_VERSION_V3 = ROLE_ADJUSTMENT_MODEL_VERSION


@dataclass(frozen=True, slots=True)
class RoleAdjustment:
    platform_id: str
    player: str
    team: str
    position: str
    depth_order: int
    factor: float
    original_projection: float
    adjusted_projection: float
    reason: str


def apply_current_role_adjustments(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...],
) -> tuple[tuple[Projection, ...], tuple[RoleAdjustment, ...]]:
    """Apply evidence-backed role changes behind healthy starters.

    Historical usage remains the primary projection. This layer handles the
    pre-lock facts that a temporary starter may now sit behind a healthy player
    and that a replacement quarterback's relief appearances may understate a
    confirmed start. Depth order alone is too noisy to lower a skill player's
    median: multi-TE packages, slot receivers, and committee backs can all be
    productive below the first row of a depth chart. A TE2+, RB3+, or WR4+
    median is reduced only when recent opportunity or snap evidence also shows
    a material role decline. The risk layer may still flag and cap exposure to
    a deep player whose median is left unchanged here.

    A structured pre-lock role report takes precedence over nominal depth
    order. The adjustment remains bounded: expanded workload raises the
    distribution 25%, committee usage lowers it 15%, and a clearly limited
    role lowers it 40%. ``normal`` suppresses a stale chart penalty without
    changing the projection.

    Finally, a healthy QB/RB/WR/TE listed first on the current depth chart is
    protected from an extreme historical-data collapse. When that player's
    median falls below 50% of the platform's slate average, the distribution
    is scaled to a conservative 60% floor. Questionable, limited, and
    committee players are deliberately excluded from this safeguard.

    When a higher-usage RB, WR, or TE is unavailable, the first healthy reserve
    is instead given a modest promotion. The result is capped at 35% above the
    current forecast unless an explicit pre-lock role report says the workload
    expanded. A player's old per-game history is a poor median after a material
    promotion, but nominal depth order alone cannot justify nearly doubling it.
    """
    if slate.sport == Sport.CFB:
        return _apply_cfb_role_adjustments(slate, projections, contexts)
    if slate.sport != Sport.NFL or not contexts:
        return projections, ()
    context_by_id = {item.platform_id: item for item in contexts}
    projection_by_id = {
        item.platform_id: item for item in projections if item.platform_id
    }
    player_by_id = {item.platform_id: item for item in slate.players}
    unavailable = {"IR", "O", "OUT", "INACTIVE", "INJURED RESERVE"}
    # Only a current-game absence creates new weekly opportunity. Long-term IR
    # production is already reflected in teammates' recent samples; promoting
    # them again every week would double-count a stale vacancy.
    skill_vacancy_statuses = {"O", "OUT", "INACTIVE"}
    healthy_leaders: set[tuple[str, Position]] = set()
    unavailable_qb1_by_team: dict[str, tuple[Player, Projection | None]] = {}
    active_qb1_by_team: dict[str, Player] = {}
    for player in slate.players:
        context = context_by_id.get(player.platform_id)
        if context is None:
            continue
        status = (context.injury_status or player.status or "").strip().upper()
        if (
            player.primary_position == Position.QB
            and context.depth_chart_position == 1
            and context.active is not False
            and status not in unavailable
        ):
            active_qb1_by_team[player.team] = player
        if context.depth_chart_position == 1 and context.active is not False and status not in unavailable:
            healthy_leaders.add((player.team, player.primary_position))
    # Current depth feeds often reorder the chart after an injury. In that
    # state the replacement is already labelled QB1 and the unavailable former
    # starter QB2, so depth order by itself loses the fact that this is a
    # replacement start. Salary order can also reverse when an injured starter
    # gets a minimum salary. In that case require an explicitly active QB1
    # and a materially stronger platform scoring history for the unavailable QB.
    for player in slate.players:
        if player.primary_position != Position.QB:
            continue
        context = context_by_id.get(player.platform_id)
        status = ((context.injury_status if context else None) or player.status or "").strip().upper()
        if status not in unavailable and (context is None or context.active is not False):
            continue
        active_qb1 = active_qb1_by_team.get(player.team)
        displaced_starter = (
            context is not None and (
                context.depth_chart_position == 1
                or (active_qb1 is not None and player.salary > active_qb1.salary)
            )
        ) or (
            active_qb1 is not None
            and context_by_id[active_qb1.platform_id].active is True
            and status in unavailable
            and (player.platform_average or 0) >= max(
                12.0, 1.25 * (active_qb1.platform_average or 0)
            )
        )
        if displaced_starter:
            existing = unavailable_qb1_by_team.get(player.team)
            if existing is None or (player.platform_average or 0) > (existing[0].platform_average or 0):
                unavailable_qb1_by_team[player.team] = (
                    player, projection_by_id.get(player.platform_id)
                )

    replacement_qb_ids: set[str] = set()
    for team, (unavailable_qb, _) in unavailable_qb1_by_team.items():
        candidates = []
        for player in slate.players:
            context = context_by_id.get(player.platform_id)
            status = (
                context.injury_status if context and context.injury_status else player.status
            )
            if (
                player.team == team
                and player.primary_position == Position.QB
                and context is not None
                and player.platform_id != unavailable_qb.platform_id
                and context.active is not False
                and (status or "").strip().upper() not in unavailable
                and player.platform_id in projection_by_id
            ):
                candidates.append(player)
        if candidates:
            replacement_qb_ids.add(min(
                candidates,
                key=lambda player: (
                    context_by_id[player.platform_id].depth_chart_position or 99,
                    -player.salary,
                ),
            ).platform_id)

    # An unavailable lead skill player can make a modest historical sample
    # misleading. Depth feeds sometimes omit the unavailable player entirely,
    # so also use the salary file's status and platform average to identify the
    # higher-usage player. Only the first healthy reserve is raised, and only to
    # his own platform average. This remains below automatically inheriting all
    # of the unavailable starter's production.
    replacement_skill_ids: set[str] = set()
    unavailable_skills: dict[tuple[str, Position], list[Player]] = {}
    for player in slate.players:
        context = context_by_id.get(player.platform_id)
        status = (
            context.injury_status if context and context.injury_status else player.status
        )
        if (
            player.primary_position in {Position.RB, Position.WR, Position.TE}
            and (status or "").strip().upper() in skill_vacancy_statuses
        ):
            unavailable_skills.setdefault(
                (player.team, player.primary_position), []
            ).append(player)
    minimum_platform_average = {
        Position.RB: 5.0,
        Position.WR: 4.0,
        Position.TE: 3.0,
    }
    for (team, position), unavailable_players in unavailable_skills.items():
        comparable_vacancy_average = max(
            (player.platform_average or 0) for player in unavailable_players
        )
        candidates = []
        for player in slate.players:
            context = context_by_id.get(player.platform_id)
            status = (
                context.injury_status if context and context.injury_status else player.status
            )
            expected_role = (
                (context.expected_role or "").strip().casefold() if context else ""
            )
            if (
                player.team == team
                and player.primary_position == position
                and context is not None
                and context.active is not False
                and (status or "").strip().upper() not in unavailable
                and not expected_role
                and (player.platform_average or 0)
                >= minimum_platform_average[position]
                # A reserve can inherit work from a comparable or stronger
                # inactive teammate. Do not award a vacancy boost to an
                # already-established star merely because a lower-volume
                # teammate is unavailable; that double-counts his existing
                # role instead of identifying newly available opportunity.
                and (player.platform_average or 0)
                <= comparable_vacancy_average * 1.25
                and player.platform_id in projection_by_id
                and not any(
                    reason.startswith(RETURNING_RECEIVER_COMPETITION)
                    for reason in projection_by_id[player.platform_id].confidence_reasons
                )
                and any(
                    (unavailable_player.platform_average or 0)
                    >= minimum_platform_average[position]
                    for unavailable_player in unavailable_players
                )
            ):
                candidates.append(player)
        if candidates:
            replacement_skill_ids.add(min(
                candidates,
                key=lambda player: context_by_id[player.platform_id].depth_chart_position or 99,
            ).platform_id)

    factors: dict[str, tuple[float, str, int]] = {}
    for player in slate.players:
        context = context_by_id.get(player.platform_id)
        projection = projection_by_id.get(player.platform_id)
        if context is None or projection is None:
            continue
        depth = context.depth_chart_position or 0
        expected_role = (context.expected_role or "").strip().casefold()
        if expected_role:
            role_factors = {
                "expanded": 1.25,
                "normal": 1.0,
                "committee": .85,
                "limited": .60,
                "competition": .93,
            }
            factor = role_factors[expected_role]
            note = f": {context.role_note}" if context.role_note else ""
            factors[player.platform_id] = (
                factor,
                f"confirmed pre-lock {expected_role} role{note}",
                depth,
            )
            continue
        if (player.team, player.primary_position) not in healthy_leaders:
            continue
        deep_skill_role = player.primary_position == Position.TE and depth >= 2
        deep_skill_role = deep_skill_role or (
            player.primary_position == Position.RB and depth >= 3
            or player.primary_position == Position.WR and depth >= 4
        )
        stability = projection.opportunity_stability
        # RB3+ is a reserve role when a healthy RB1 is present. Historical
        # spot-start production must not preserve a starter-level median after
        # the lead back returns; unlike WR/TE depth labels, this is not merely
        # a formation distinction. An explicit current role report can still
        # override this above.
        reserve_running_back = (
            player.primary_position == Position.RB and depth >= 3
        )
        if reserve_running_back:
            factor = .60
            factors[player.platform_id] = (
                factor,
                f"RB{depth} behind an active RB1; reserve-role projection applied",
                depth,
            )
        elif deep_skill_role and stability is not None and stability < .60:
            factor = .75 if stability < .35 else .85
            factors[player.platform_id] = (
                factor,
                (
                    f"{player.primary_position.value}{depth} behind an active starter "
                    f"with confirmed recent opportunity decline ({stability:.0%} retained)"
                ),
                depth,
            )

    adjusted: list[Projection] = []
    audit: list[RoleAdjustment] = []
    for projection in projections:
        if projection.platform_id in replacement_qb_ids:
            player = player_by_id[projection.platform_id]
            unavailable_qb, starter = unavailable_qb1_by_team[player.team]

            # A confirmed replacement deserves a viable starter projection,
            # but not the same certainty as the established QB he replaced.
            # Preserve ceiling outcomes while trimming the median and widening
            # the downside. This prevents a reordered depth chart from making
            # a replacement look like an ordinary healthy QB1.
            replacement_share = .65

            def promoted(current, starter_value):
                if starter_value is None:
                    return current
                target = starter_value * replacement_share
                return target if current is None else max(current, target)

            anchor = (
                starter.projected_points * replacement_share
                if starter is not None
                else (unavailable_qb.platform_average or 0) * replacement_share
            )
            target = max(projection.projected_points * .90, anchor)
            factor = target / projection.projected_points if projection.projected_points else 1.0
            bust = projection.bust_probability
            starter_bust = starter.bust_probability if starter is not None else None
            replacement_bust = min(1.0, (starter_bust or .10) + .25)
            bust = replacement_bust if bust is None else max(bust, replacement_bust)
            starter_ceiling = starter.ceiling if starter is not None else None
            starter_p75 = starter.p75 if starter is not None else None
            starter_p90 = starter.p90 if starter is not None else None
            p75 = promoted(projection.p75, starter_p75)
            if p75 is not None:
                p75 = max(target, p75)
            p90 = promoted(projection.p90, starter_p90)
            if p90 is not None:
                p90 = max(p75 if p75 is not None else target, p90)
            ceiling = promoted(projection.ceiling, starter_ceiling)
            if ceiling is not None:
                ceiling = max(target, ceiling)
            updated = replace(
                projection,
                projected_points=target,
                floor=(projection.floor * factor if projection.floor is not None else None),
                ceiling=ceiling,
                p10=(projection.p10 * factor if projection.p10 is not None else None),
                p25=(projection.p25 * factor if projection.p25 is not None else None),
                p75=p75,
                p90=p90,
                bust_probability=bust,
            )
            adjusted.append(updated)
            audit.append(RoleAdjustment(
                platform_id=player.platform_id,
                player=player.name,
                team=player.team,
                position=player.primary_position.value,
                depth_order=context_by_id[player.platform_id].depth_chart_position or 2,
                factor=factor,
                original_projection=projection.projected_points,
                adjusted_projection=updated.projected_points,
                reason=(
                    f"replacement QB for unavailable higher-priority starter "
                    f"{unavailable_qb.name}; uncertainty adjustment applied"
                ),
            ))
            continue
        if projection.platform_id in replacement_skill_ids:
            player = player_by_id[projection.platform_id]
            current_depth = (
                context_by_id[player.platform_id].depth_chart_position or 1
            )
            if current_depth == 1:
                # Some feeds reorder the replacement to RB1/WR1 after the
                # starter is ruled out. That is stronger evidence than an
                # ordinary reserve promotion and must not make the opportunity
                # disappear from this branch.
                unavailable_average = max(
                    (item.platform_average or 0)
                    for item in unavailable_skills[
                        (player.team, player.primary_position)
                    ]
                )
                inherited_share = (
                    .55 if player.primary_position == Position.RB else .45
                )
                promoted_baseline = max(
                    projection.projected_points,
                    player.platform_average or 0,
                    unavailable_average * inherited_share,
                )
                target = min(
                    promoted_baseline * 1.05,
                    projection.projected_points * 2.25,
                )
            else:
                promoted_baseline = max(
                    projection.projected_points,
                    player.platform_average or 0,
                )
                target = min(
                    promoted_baseline * 1.10,
                    projection.projected_points * 1.35,
                )
            factor = target / projection.projected_points
            scale = lambda value: value * factor if value is not None else None
            # Historical ranges describe the player's old role. A newly
            # promoted starter needs a wider upper range as well as a higher
            # median; otherwise a productive reserve can remain ineligible for
            # Captain/MVP even after inheriting starter-level opportunity.
            promoted_ceiling = max(
                scale(projection.ceiling) or target,
                target * 1.80,
            )
            promoted_p75 = max(
                scale(projection.p75) or target,
                target * 1.30,
            )
            updated = replace(
                projection,
                projected_points=target,
                floor=scale(projection.floor),
                ceiling=promoted_ceiling,
                p10=scale(projection.p10),
                p25=scale(projection.p25),
                p75=min(promoted_p75, promoted_ceiling),
                p90=promoted_ceiling,
            )
            adjusted.append(updated)
            audit.append(RoleAdjustment(
                platform_id=player.platform_id,
                player=player.name,
                team=player.team,
                position=player.primary_position.value,
                depth_order=context_by_id[player.platform_id].depth_chart_position or 2,
                factor=factor,
                original_projection=projection.projected_points,
                adjusted_projection=updated.projected_points,
                reason=(
                    f"next healthy {player.primary_position.value} behind a "
                    "higher-usage unavailable player; bounded opportunity uplift"
                ),
            ))
            continue
        detail = factors.get(projection.platform_id or "")
        player = player_by_id.get(projection.platform_id or "")
        if (
            player is not None
            and player.primary_position == Position.DST
            and player.opponent in unavailable_qb1_by_team
        ):
            factor = 1.15
            scale = lambda value, multiplier=factor: (
                value * multiplier if value is not None else None
            )
            updated = replace(
                projection,
                projected_points=projection.projected_points * factor,
                ceiling=scale(projection.ceiling, 1.20),
                p75=scale(projection.p75, 1.15),
                p90=scale(projection.p90, 1.20),
                bust_probability=(
                    max(0.0, projection.bust_probability - .05)
                    if projection.bust_probability is not None else None
                ),
            )
            adjusted.append(updated)
            audit.append(RoleAdjustment(
                platform_id=player.platform_id,
                player=player.name,
                team=player.team,
                position=player.primary_position.value,
                depth_order=0,
                factor=factor,
                original_projection=projection.projected_points,
                adjusted_projection=updated.projected_points,
                reason="opponent is starting a replacement quarterback",
            ))
            continue
        if detail is None:
            adjusted.append(projection)
            continue
        factor, reason, depth = detail
        scale = lambda value: value * factor if value is not None else None
        bust = projection.bust_probability
        if bust is not None:
            bust = min(1.0, 1 - (1 - bust) * factor)
        updated = replace(
            projection,
            projected_points=projection.projected_points * factor,
            floor=scale(projection.floor),
            ceiling=scale(projection.ceiling),
            p10=scale(projection.p10),
            p25=scale(projection.p25),
            p75=scale(projection.p75),
            p90=scale(projection.p90),
            bust_probability=bust,
        )
        adjusted.append(updated)
        player = player_by_id[projection.platform_id]
        audit.append(RoleAdjustment(
            platform_id=player.platform_id,
            player=player.name,
            team=player.team,
            position=player.primary_position.value,
            depth_order=depth,
            factor=factor,
            original_projection=projection.projected_points,
            adjusted_projection=updated.projected_points,
            reason=reason,
        ))
    guarded: list[Projection] = []
    uncertain = {"Q", "QUESTIONABLE", "D", "DOUBTFUL"}
    guardrail_positions = {Position.QB, Position.RB, Position.WR, Position.TE}
    for projection in adjusted:
        platform_id = projection.platform_id or ""
        player = player_by_id.get(platform_id)
        context = context_by_id.get(platform_id)
        if player is None or context is None:
            guarded.append(projection)
            continue
        status = (context.injury_status or player.status or "").strip().upper()
        expected_role = (context.expected_role or "").strip().casefold()
        platform_average = player.platform_average or 0.0
        minimum_starter_average = 5.0 if player.primary_position == Position.RB else 0.0
        eligible = (
            player.primary_position in guardrail_positions
            and context.depth_chart_position == 1
            and context.active is not False
            and status not in unavailable | uncertain
            and expected_role not in {"committee", "limited"}
            and platform_average >= minimum_starter_average
            and platform_average > 0
            and projection.projected_points > 0
        )
        trigger = platform_average * .50
        if not eligible or projection.projected_points >= trigger:
            guarded.append(projection)
            continue

        # A confirmed, healthy QB1 is materially different from the other
        # skill-position starters guarded here. Every offensive snap flows
        # through him, and a couple of extreme run-heavy or partial box-score
        # samples can otherwise drive the historical forecast below kickers.
        # The salary feed's season average is therefore a stronger anchor for
        # quarterbacks. Limited/questionable players and non-QB1s are already
        # excluded by ``eligible`` above.
        starter_floor_ratio = .80 if player.primary_position == Position.QB else .60
        target = platform_average * starter_floor_ratio
        factor = target / projection.projected_points
        scale = lambda value: value * factor if value is not None else None
        # The starter floor corrects a relief/partial-game median. It should
        # not multiply an already noisy one-game upper tail without bound.
        guarded_ceiling = min(
            scale(projection.ceiling) or target * 1.8,
            target * 2.25,
        )
        guarded_p75 = min(
            scale(projection.p75) or target * 1.3,
            target * 1.65,
            guarded_ceiling,
        )
        guarded_p90 = min(
            scale(projection.p90) or guarded_ceiling,
            guarded_ceiling,
        )
        updated = replace(
            projection,
            projected_points=target,
            floor=scale(projection.floor),
            ceiling=guarded_ceiling,
            p10=scale(projection.p10),
            p25=scale(projection.p25),
            p75=guarded_p75,
            p90=guarded_p90,
        )
        guarded.append(updated)
        audit.append(RoleAdjustment(
            platform_id=player.platform_id,
            player=player.name,
            team=player.team,
            position=player.primary_position.value,
            depth_order=1,
            factor=factor,
            original_projection=projection.projected_points,
            adjusted_projection=updated.projected_points,
            reason=(
                "healthy depth-chart starter guardrail: projection was below "
                "50% of the platform slate average"
            ),
        ))
    return tuple(guarded), tuple(audit)


def preserve_showdown_rb1_ceiling(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...],
) -> tuple[tuple[Projection, ...], tuple[RoleAdjustment, ...]]:
    """Keep a market-confirmed RB1 in the multiplier candidate set.

    This is deliberately an upper-tail safeguard, not a workload promotion.
    A nominal RB1 can still lead a committee and retain the same conservative
    median. When the player is active, has two current prop markets, and is not
    explicitly limited, preserve a plausible touchdown-driven Showdown ceiling.
    """
    if (
        slate.sport != Sport.NFL
        or slate.contest_format != ContestFormat.SINGLE_GAME
        or not contexts
    ):
        return projections, ()
    players = {player.platform_id: player for player in slate.players}
    context_by_id = {item.platform_id: item for item in contexts}
    unavailable = {"IR", "O", "OUT", "INACTIVE", "INJURED RESERVE"}
    output = []
    audit = []
    for projection in projections:
        player = players.get(projection.platform_id or "")
        context = context_by_id.get(projection.platform_id or "")
        if player is None or context is None:
            output.append(projection)
            continue
        status = (context.injury_status or player.status or "").strip().upper()
        expected_role = (context.expected_role or "").strip().casefold()
        eligible = (
            player.primary_position == Position.RB
            and context.depth_chart_position == 1
            and context.active is not False
            and status not in unavailable
            and expected_role != "limited"
            and (projection.prop_market_count or 0) >= 2
            and projection.prop_coverage_checked
            and (player.platform_average or 0) >= 5
            and projection.projected_points > 0
        )
        current_ceiling = projection.ceiling or projection.projected_points
        if not eligible or current_ceiling >= 18:
            output.append(projection)
            continue
        guarded_ceiling = max(
            18.0,
            min(
                (player.platform_average or 0) * 2.25,
                projection.projected_points * 3.5,
            ),
        )
        guarded_p90 = max(
            projection.p90 or projection.projected_points,
            guarded_ceiling * .90,
        )
        updated = replace(
            projection,
            ceiling=guarded_ceiling,
            p90=min(guarded_ceiling, guarded_p90),
        )
        output.append(updated)
        audit.append(RoleAdjustment(
            platform_id=player.platform_id,
            player=player.name,
            team=player.team,
            position=player.primary_position.value,
            depth_order=1,
            factor=1.0,
            original_projection=projection.projected_points,
            adjusted_projection=projection.projected_points,
            reason=(
                "active RB1 with two current prop markets; preserved a "
                "touchdown-driven Showdown ceiling without raising the median"
            ),
        ))
    return tuple(output), tuple(audit)


def _apply_cfb_role_adjustments(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[PlayerContext, ...],
) -> tuple[tuple[Projection, ...], tuple[RoleAdjustment, ...]]:
    """Apply bounded current-role corrections to CFB distributions.

    College depth charts are less authoritative than NFL active-roster data,
    so ordinary RB2/WR2 labels do not change a median by themselves. Explicit
    role reports, reserve listings, backup quarterbacks, and deep players with
    unstable recent opportunity do. This closes the gap where a stale season
    sample could remain the optimizer's median despite a current reserve role.
    """
    if not contexts:
        return projections, ()
    players = {player.platform_id: player for player in slate.players}
    context_by_id = {item.platform_id: item for item in contexts}
    adjusted = []
    audit = []
    role_factors = {
        "expanded": 1.15,
        "normal": 1.0,
        "committee": .85,
        "limited": .55,
        "competition": .93,
    }
    for projection in projections:
        player_id = projection.platform_id or ""
        player = players.get(player_id)
        context = context_by_id.get(player_id)
        if player is None or context is None:
            adjusted.append(projection)
            continue
        depth = context.depth_chart_position or 0
        expected_role = (context.expected_role or "").strip().casefold()
        factor = 1.0
        reason = ""
        if expected_role in role_factors:
            factor = (
                .45 if expected_role == "limited" and depth >= 99
                else role_factors[expected_role]
            )
            reason = f"confirmed pre-lock {expected_role} role"
            if context.role_note:
                reason += f": {context.role_note}"
        elif player.primary_position == Position.QB and depth >= 2:
            factor = .55
            reason = f"QB{depth} on the current depth chart"
        elif depth >= 99:
            factor = .45
            reason = "listed outside the playable depth chart"
        elif (
            projection.opportunity_stability is not None
            and projection.opportunity_stability < .60
        ):
            if player.primary_position == Position.RB and depth >= 3:
                factor = .65
            elif player.primary_position == Position.TE and depth >= 2:
                factor = .75
            elif player.primary_position == Position.WR and depth >= 3:
                factor = .75
            if factor < 1:
                reason = (
                    f"{player.primary_position.value}{depth} with unstable "
                    "recent team-opportunity share"
                )
        if abs(factor - 1) < .001:
            adjusted.append(projection)
            continue

        def scale(value):
            return value * factor if value is not None else None

        bust = projection.bust_probability
        if factor < 1:
            bust = max(bust or 0, .60 if factor <= .55 else .48)
        updated = replace(
            projection,
            projected_points=projection.projected_points * factor,
            floor=scale(projection.floor),
            ceiling=scale(projection.ceiling),
            p10=scale(projection.p10),
            p25=scale(projection.p25),
            p75=scale(projection.p75),
            p90=scale(projection.p90),
            bust_probability=bust,
        )
        adjusted.append(updated)
        audit.append(RoleAdjustment(
            platform_id=player_id,
            player=player.name,
            team=player.team,
            position=player.primary_position.value,
            depth_order=depth,
            factor=factor,
            original_projection=projection.projected_points,
            adjusted_projection=updated.projected_points,
            reason=reason,
        ))
    return tuple(adjusted), tuple(audit)
