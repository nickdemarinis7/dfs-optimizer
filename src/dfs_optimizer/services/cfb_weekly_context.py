from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json

from dfs_optimizer.data_sources.cfb_game_context import CFBGameContext
from dfs_optimizer.models import Position, Projection, Slate, Sport


@dataclass(frozen=True, slots=True)
class CFBWeeklyAdjustment:
    platform_id: str
    player: str
    team: str
    factor: float
    reasons: tuple[str, ...]


def apply_cfb_weekly_context(
    slate: Slate,
    projections: tuple[Projection, ...],
    contexts: tuple[CFBGameContext, ...],
) -> tuple[tuple[Projection, ...], tuple[CFBWeeklyAdjustment, ...]]:
    """Apply small, auditable CFB weather adjustments.

    Market totals already capture much of the expected environment. These
    multipliers therefore respond only to conditions that directly affect ball
    handling and passing, and remain bounded to avoid double counting.
    """
    if slate.sport != Sport.CFB or not contexts:
        return projections, ()
    by_team = {item.team: item for item in contexts}
    players = {item.platform_id: item for item in slate.players}
    output = []
    audit = []
    for projection in projections:
        player = players.get(projection.platform_id or "")
        context = by_team.get(projection.team)
        if player is None or context is None or context.indoor is True:
            output.append(projection)
            continue
        factor = 1.0
        reasons = []
        wind = context.wind_mph or 0
        condition = (context.condition or "").casefold()
        adverse_precipitation = any(
            word in condition for word in ("rain", "snow", "storm", "sleet")
        )
        if player.primary_position in {Position.QB, Position.WR, Position.TE}:
            if wind >= 20:
                factor *= .94
                reasons.append(f"outdoor wind {wind:.0f} mph")
            elif wind >= 15:
                factor *= .97
                reasons.append(f"outdoor wind {wind:.0f} mph")
            if adverse_precipitation:
                factor *= .98
                reasons.append(context.condition or "adverse precipitation")
            if context.temperature_f is not None and context.temperature_f <= 25:
                factor *= .98
                reasons.append(f"temperature {context.temperature_f:.0f}°F")
        factor = max(.92, min(1.02, factor))
        if abs(factor - 1) < .001:
            output.append(projection)
            continue

        def scale(value):
            return round(value * factor, 3) if value is not None else None

        updated = replace(
            projection,
            projected_points=round(projection.projected_points * factor, 3),
            floor=scale(projection.floor),
            ceiling=scale(projection.ceiling),
            p10=scale(projection.p10),
            p25=scale(projection.p25),
            p75=scale(projection.p75),
            p90=scale(projection.p90),
        )
        output.append(updated)
        audit.append(CFBWeeklyAdjustment(
            platform_id=projection.platform_id or "",
            player=projection.name,
            team=projection.team,
            factor=factor,
            reasons=tuple(reasons),
        ))
    return tuple(output), tuple(audit)


def cfb_weekly_context_snapshot(
    contexts: tuple[CFBGameContext, ...],
    adjustments: tuple[CFBWeeklyAdjustment, ...],
) -> bytes:
    return (json.dumps({
        "games": [asdict(item) for item in contexts],
        "adjustments": [asdict(item) for item in adjustments],
    }, indent=2) + "\n").encode()


def load_cfb_weekly_context_snapshot(
    content: bytes | str,
) -> tuple[tuple[CFBGameContext, ...], tuple[CFBWeeklyAdjustment, ...]]:
    text = content.decode("utf-8") if isinstance(content, bytes) else content
    payload = json.loads(text)
    return (
        tuple(CFBGameContext(**item) for item in payload.get("games", ())),
        tuple(
            CFBWeeklyAdjustment(
                **{**item, "reasons": tuple(item.get("reasons", ()))}
            )
            for item in payload.get("adjustments", ())
        ),
    )
