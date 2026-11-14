from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
import csv
import json
import re

from dfs_optimizer.models import Position, Projection, Slate, Sport
from dfs_optimizer.data_sources.nfl_wr_cb_matchups import WRCornerMatchup
from .player_context import PlayerContext


TEAM_ALIASES = {"JAC": "JAX", "LA": "LAR", "WSH": "WAS"}
UNAVAILABLE_STATUSES = {"out", "doubtful", "injured reserve", "reserve/injured"}


@dataclass(frozen=True, slots=True)
class CornerbackProfile:
    team: str
    name: str
    alignment: str
    depth: int
    recent_snap_share: float | None
    season_snap_share: float | None
    injury_status: str | None
    available: bool


@dataclass(frozen=True, slots=True)
class ReceiverMatchupAdjustment:
    platform_id: str
    player: str
    opponent: str
    median_multiplier: float
    ceiling_multiplier: float
    confidence: str
    reason: str
    shadow_assignment: str = "unknown"


def build_cornerback_profiles(
    slate: Slate,
    cache_dir: str | Path,
    *,
    season: int,
    week: int,
) -> tuple[CornerbackProfile, ...]:
    """Build current CB profiles from free, auditable nflverse inputs.

    LCB/RCB/NB describes depth-chart alignment, not a verified shadow
    assignment. We intentionally preserve that distinction.
    """
    if slate.sport != Sport.NFL:
        return ()
    cache = Path(cache_dir)
    depth_rows = _read_csv(cache / f"depth_charts_{season}.csv")
    if not depth_rows:
        return ()
    valid_rows = [row for row in depth_rows if _team(row.get("team")) in slate.teams]
    latest = max((row.get("dt", "") for row in valid_rows), default="")
    depth_rows = [row for row in valid_rows if row.get("dt", "") == latest]

    snap_rows = [
        row for row in _read_csv(cache / f"snap_counts_{season}.csv")
        if _as_int(row.get("week")) <= week and _team(row.get("team")) in slate.teams
    ]
    injuries = [
        row for row in _read_csv(cache / f"injuries_{season}.csv")
        if _as_int(row.get("week")) == week and _team(row.get("team")) in slate.teams
    ]
    injuries_by_key = {
        (_team(row.get("team")), _name(row.get("full_name"))): row
        for row in injuries
    }

    profiles = []
    for row in depth_rows:
        alignment = (row.get("pos_abb") or "").upper()
        if alignment not in {"LCB", "RCB", "NB"}:
            continue
        depth = _as_int(row.get("pos_rank"), default=99)
        if depth > 2:
            continue
        team = _team(row.get("team"))
        name = (row.get("player_name") or "").strip()
        player_snaps = [
            item for item in snap_rows
            if _team(item.get("team")) == team
            and _name(item.get("player")) == _name(name)
        ]
        player_snaps.sort(key=lambda item: _as_int(item.get("week")))
        season_shares = [_as_float(item.get("defense_pct")) for item in player_snaps]
        season_shares = [value for value in season_shares if value is not None]
        recent = season_shares[-3:]
        injury = injuries_by_key.get((team, _name(name)), {})
        status = (injury.get("report_status") or "").strip() or None
        status_key = (status or "").lower()
        profiles.append(CornerbackProfile(
            team=team,
            name=name,
            alignment=alignment,
            depth=depth,
            recent_snap_share=(sum(recent) / len(recent) if recent else None),
            season_snap_share=(sum(season_shares) / len(season_shares) if season_shares else None),
            injury_status=status,
            available=not any(label in status_key for label in UNAVAILABLE_STATUSES),
        ))
    return tuple(sorted(profiles, key=lambda item: (item.team, item.alignment, item.depth)))


def apply_receiver_matchup_context(
    slate: Slate,
    projections: tuple[Projection, ...],
    profiles: tuple[CornerbackProfile, ...],
    player_context: tuple[PlayerContext, ...] = (),
    wr_cb_matchups: tuple[WRCornerMatchup, ...] = (),
) -> tuple[tuple[Projection, ...], tuple[ReceiverMatchupAdjustment, ...]]:
    """Apply bounded WR adjustments for explicitly weakened CB groups.

    Healthy CB production is informational only: interceptions and passes
    defended do not establish coverage quality or a shadow assignment. A
    projection changes only when a starting corner is explicitly unavailable.
    """
    if slate.sport != Sport.NFL or (not profiles and not wr_cb_matchups):
        return projections, ()
    starters_by_team: dict[str, list[CornerbackProfile]] = {}
    for profile in profiles:
        if profile.depth == 1:
            starters_by_team.setdefault(profile.team, []).append(profile)

    player_by_id = {player.platform_id: player for player in slate.players}
    context_by_id = {item.platform_id: item for item in player_context}
    matchup_by_key = {
        (_name(item.receiver), _team(item.receiver_team)): item
        for item in wr_cb_matchups
    }
    adjusted = []
    adjustments = []
    for projection in projections:
        player = player_by_id.get(projection.platform_id or "")
        if player is None or player.primary_position != Position.WR:
            adjusted.append(projection)
            continue
        opponent = _team(player.opponent)
        matchup = matchup_by_key.get((_name(player.name), _team(player.team)))
        if matchup is not None and _team(matchup.defense) != opponent:
            matchup = None
        alignment = (
            context_by_id.get(player.platform_id).alignment
            if context_by_id.get(player.platform_id) is not None
            else None
        )
        expected_corner_role = {
            "LEFT": "RCB",
            "RIGHT": "LCB",
            "SLOT": "NB",
        }.get(alignment)
        unavailable_starters = [
            item for item in starters_by_team.get(opponent, ()) if not item.available
        ]
        if matchup is not None and matchup.projected_shadow:
            unavailable = [
                item for item in unavailable_starters
                if _name(item.name) == _name(matchup.defender)
            ]
        else:
            unavailable = (
                [item for item in unavailable_starters if item.alignment == expected_corner_role]
                if expected_corner_role
                else unavailable_starters
            )
        if not unavailable:
            adjusted.append(projection)
            if matchup is not None and matchup.projected_shadow:
                reason = (
                    f"ESPN projects {matchup.defender} to shadow {player.name}. "
                    "This is a pregame analyst projection, not a confirmed assignment."
                )
                adjustments.append(ReceiverMatchupAdjustment(
                    platform_id=player.platform_id,
                    player=player.name,
                    opponent=opponent,
                    median_multiplier=1.0,
                    ceiling_multiplier=1.0,
                    confidence="medium",
                    reason=reason,
                    shadow_assignment=matchup.defender,
                ))
            continue
        outside = sum(item.alignment in {"LCB", "RCB"} for item in unavailable)
        nickel = sum(item.alignment == "NB" for item in unavailable)
        median_multiplier = min(1.04, 1 + (.02 * outside) + (.01 * nickel))
        ceiling_multiplier = min(1.08, 1 + (.05 * outside) + (.03 * nickel))
        names = ", ".join(f"{item.name} ({item.alignment}, {item.injury_status})" for item in unavailable)
        alignment_note = (
            f" Ourlads lists the receiver at {alignment}; this is a field-side matchup,"
            if alignment
            else " Receiver alignment was unavailable;"
        )
        reason = (
            f"Opposing starting corner unavailable: {names}.{alignment_note} "
            "not a verified shadow assignment."
        )
        adjusted.append(_scale_receiver_projection(
            projection, median_multiplier, ceiling_multiplier, reason
        ))
        adjustments.append(ReceiverMatchupAdjustment(
            platform_id=player.platform_id,
            player=player.name,
            opponent=opponent,
            median_multiplier=median_multiplier,
            ceiling_multiplier=ceiling_multiplier,
            confidence="medium",
            reason=reason,
            shadow_assignment=(
                matchup.defender
                if matchup is not None and matchup.projected_shadow
                else "unknown"
            ),
        ))
    return tuple(adjusted), tuple(adjustments)


def defensive_matchup_snapshot(
    profiles: tuple[CornerbackProfile, ...],
    adjustments: tuple[ReceiverMatchupAdjustment, ...],
    wr_cb_matchups: tuple[WRCornerMatchup, ...] = (),
) -> bytes:
    return json.dumps({
        "methodology": {
            "depth_alignments": "LCB/RCB/NB are field alignments, not shadow assignments",
            "shadow_assignments": "unknown unless supplied by verified coverage data",
        },
        "cornerbacks": [asdict(item) for item in profiles],
        "receiver_adjustments": [asdict(item) for item in adjustments],
        "published_wr_cb_matchups": [asdict(item) for item in wr_cb_matchups],
    }, indent=2, sort_keys=True).encode("utf-8")


def _scale_receiver_projection(
    projection: Projection,
    median_multiplier: float,
    ceiling_multiplier: float,
    reason: str,
) -> Projection:
    median = projection.projected_points * median_multiplier
    floor = projection.floor * median_multiplier if projection.floor is not None else None
    ceiling = projection.ceiling * ceiling_multiplier if projection.ceiling is not None else None
    p10 = projection.p10 * median_multiplier if projection.p10 is not None else None
    p25 = projection.p25 * median_multiplier if projection.p25 is not None else None
    p75 = projection.p75 * ceiling_multiplier if projection.p75 is not None else None
    p90 = projection.p90 * ceiling_multiplier if projection.p90 is not None else None
    return replace(
        projection,
        projected_points=median,
        floor=floor,
        ceiling=max(median, ceiling) if ceiling is not None else None,
        p10=p10,
        p25=min(median, p25) if p25 is not None else None,
        p75=max(median, p75) if p75 is not None else None,
        p90=max(p75 or median, p90) if p90 is not None else None,
        confidence_reasons=projection.confidence_reasons + (reason,),
    )


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _team(value: str | None) -> str:
    team = (value or "").strip().upper()
    return TEAM_ALIASES.get(team, team)


def _name(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _as_int(value: str | None, *, default: int = 0) -> int:
    try:
        return int(float(value or ""))
    except ValueError:
        return default


def _as_float(value: str | None) -> float | None:
    try:
        return float(value or "")
    except ValueError:
        return None
