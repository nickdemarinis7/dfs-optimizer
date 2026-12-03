from __future__ import annotations

from dataclasses import dataclass, replace
import re
import unicodedata

from dfs_optimizer.data_sources.cfb_usage import CFBPlayerUsage
from dfs_optimizer.models import Position, Projection, Slate


@dataclass(frozen=True, slots=True)
class CFBUsageAdjustment:
    platform_id: str
    player: str
    position: str
    usage: float
    factor: float
    reason: str


def apply_cfb_player_usage(
    slate: Slate,
    projections: tuple[Projection, ...],
    usage_rows: tuple[CFBPlayerUsage, ...],
    team_names: dict[str, str] | None = None,
) -> tuple[tuple[Projection, ...], tuple[CFBUsageAdjustment, ...]]:
    """Apply a bounded role-confirmation signal from season-to-date CFBD usage."""
    players = {player.platform_id: player for player in slate.players}
    by_name: dict[str, list[CFBPlayerUsage]] = {}
    for row in usage_rows:
        by_name.setdefault(_normalize(row.name), []).append(row)

    adjusted = []
    details = []
    for projection in projections:
        player = players.get(projection.platform_id or "")
        if player is None or player.primary_position not in {
            Position.RB, Position.WR, Position.TE,
        }:
            adjusted.append(projection)
            continue
        candidates = by_name.get(_normalize(projection.name), ())
        expected_team = (team_names or {}).get(player.team, player.team)
        matched = _best_match(
            candidates, expected_team, player.primary_position.value
        )
        if matched is None:
            adjusted.append(projection)
            continue
        role_usage = (
            max(matched.rush_usage, matched.pass_usage * .65)
            if player.primary_position == Position.RB
            else matched.pass_usage
        )
        factor, reason = _usage_factor(
            player.primary_position, role_usage, matched.overall
        )
        if factor == 1:
            adjusted.append(projection)
            continue
        updated = _scale_projection(projection, factor)
        adjusted.append(updated)
        details.append(CFBUsageAdjustment(
            platform_id=projection.platform_id or "",
            player=projection.name,
            position=player.primary_position.value,
            usage=role_usage,
            factor=factor,
            reason=reason,
        ))
    return tuple(adjusted), tuple(details)


def _usage_factor(
    position: Position,
    usage: float,
    overall_usage: float | None = None,
) -> tuple[float, str]:
    overall = usage if overall_usage is None else overall_usage
    if position == Position.RB:
        if overall < .04:
            return .82, "very low total offensive involvement"
        if overall < .07 and usage < .20:
            return .88, "low total offensive involvement"
        if usage >= .38 and overall >= .12:
            return 1.04, "high season rush/receiving involvement"
        if usage < .10:
            return .88, "very low season rush/receiving involvement"
        if usage < .16:
            return .95, "low season rush/receiving involvement"
    else:
        # Passing-game share alone can make a rotational receiver look like a
        # normal starter when he participates in very little of the offense.
        # Require total involvement before preserving or boosting that role.
        if overall < .035:
            return .82, "very low total offensive involvement"
        if overall < .065 and usage < .18:
            return .88, "low total offensive involvement"
        if overall < .09 and usage < .14:
            return .95, "modest total offensive involvement"
        if usage >= .24 and overall >= .10:
            return 1.04, "high season passing-game involvement"
        if usage < .06:
            return .88, "very low season passing-game involvement"
        if usage < .10:
            return .95, "low season passing-game involvement"
    return 1.0, "usage within the expected role range"


def _scale_projection(item: Projection, factor: float) -> Projection:
    def scaled(value: float | None) -> float | None:
        return None if value is None else max(0.0, value * factor)

    return replace(
        item,
        projected_points=item.projected_points * factor,
        floor=scaled(item.floor),
        ceiling=scaled(item.ceiling),
        p10=scaled(item.p10),
        p25=scaled(item.p25),
        p75=scaled(item.p75),
        p90=scaled(item.p90),
    )


def _best_match(
    candidates: tuple[CFBPlayerUsage, ...] | list[CFBPlayerUsage],
    team: str,
    position: str,
) -> CFBPlayerUsage | None:
    if not candidates:
        return None
    team_key = _normalize_team(team)
    team_matches = [
        row for row in candidates if _normalize_team(row.team) == team_key
    ]
    if not team_matches:
        # Never allow a unique same-name player on another school to act as a
        # fallback. CFB rosters contain enough duplicate names for that to
        # create large, silent role errors.
        return None
    position_matches = [
        row for row in team_matches if row.position == position
    ]
    if len(position_matches) == 1:
        return position_matches[0]
    # DraftKings/FanDuel position eligibility can differ from the provider's
    # roster designation (most commonly WR/TE). A unique same-school match is
    # still safe when the position label differs.
    return team_matches[0] if len(team_matches) == 1 else None


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _normalize_team(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())
