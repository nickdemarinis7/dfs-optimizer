from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
import math

from dfs_optimizer.models import ContestFormat, Position, Projection, Slate, Sport
from dfs_optimizer.rules import classic_rules_for, single_game_rules_for


NFL_SHOWDOWN_OWNERSHIP_MODEL_VERSION = "nfl-showdown-v2"
NFL_CLASSIC_OWNERSHIP_MODEL_VERSION = "nfl-classic-v2"

# Version 1 spread too much ownership across fringe players. A modestly
# sharper softmax improved held-out contest ownership error without forcing
# every slate toward a handful of maximum-owned players.
NFL_CLASSIC_OWNERSHIP_TEMPERATURE = 1.35
NFL_SHOWDOWN_OWNERSHIP_TEMPERATURE = 1.15
OWNERSHIP_CALIBRATION_VERSION = "ownership-bias-calibration-v1"


@dataclass(frozen=True, slots=True)
class OwnershipCalibrationReport:
    applied: bool
    slate_records: int
    player_samples: int
    position_adjustments: tuple[tuple[str, float], ...] = ()


def calibrate_estimated_ownership(
    slate: Slate,
    projections: tuple[Projection, ...],
    records: tuple[dict, ...],
    *,
    minimum_samples: int = 20,
    minimum_position_samples: int = 8,
) -> tuple[tuple[Projection, ...], OwnershipCalibrationReport]:
    """Correct recurring bias using only the same platform and format."""
    matching = tuple(
        record for record in records
        if record.get("platform") == slate.platform.value
        and record.get("sport") == slate.sport.value
        and record.get("contest_format") == slate.contest_format.value
    )
    errors_by_position: dict[str, list[float]] = defaultdict(list)
    samples = 0
    for record in matching:
        for row in record.get("player_calibration", ()):
            projected = row.get("projected_ownership")
            actual = row.get("actual_ownership")
            if projected is None or actual is None:
                continue
            errors_by_position[str(row.get("position") or "Unknown")].append(
                float(actual) - float(projected)
            )
            samples += 1
    if samples < minimum_samples:
        return projections, OwnershipCalibrationReport(False, len(matching), samples)

    adjustments = {
        position: max(-5.0, min(5.0, sum(errors) / len(errors)))
        * len(errors) / (len(errors) + 20)
        for position, errors in errors_by_position.items()
        if len(errors) >= minimum_position_samples
    }
    if not adjustments:
        return projections, OwnershipCalibrationReport(False, len(matching), samples)

    players = {player.platform_id: player for player in slate.players}
    corrected = {
        item.platform_id: max(
            0.05,
            (item.projected_ownership or 0)
            + adjustments.get(players[item.platform_id].primary_position.value, 0),
        )
        for item in projections
        if item.platform_id in players and item.projected_ownership is not None
    }
    roster_size = (
        single_game_rules_for(slate.platform).lineup_size
        if slate.contest_format == ContestFormat.SINGLE_GAME
        else classic_rules_for(slate.platform, slate.sport).lineup_size
    )
    cap = 85.0 if slate.contest_format == ContestFormat.SINGLE_GAME else 45.0
    normalized = _scale_with_cap(corrected, roster_size * 100.0, cap=cap)
    output = tuple(
        replace(item, projected_ownership=round(normalized[item.platform_id], 2))
        if item.platform_id in normalized else item
        for item in projections
    )
    return output, OwnershipCalibrationReport(
        True,
        len(matching),
        samples,
        tuple(sorted((key, round(value, 3)) for key, value in adjustments.items())),
    )


def apply_saved_ownership_calibration(
    slate: Slate,
    projections: tuple[Projection, ...],
    position_adjustments,
) -> tuple[Projection, ...]:
    """Replay a calibration captured in a run package without live records."""
    adjustments = {str(key): float(value) for key, value in position_adjustments}
    if not adjustments:
        return projections
    players = {player.platform_id: player for player in slate.players}
    corrected = {
        item.platform_id: max(
            .05,
            (item.projected_ownership or 0)
            + adjustments.get(players[item.platform_id].primary_position.value, 0),
        )
        for item in projections
        if item.platform_id in players and item.projected_ownership is not None
    }
    roster_size = (
        single_game_rules_for(slate.platform).lineup_size
        if slate.contest_format == ContestFormat.SINGLE_GAME
        else classic_rules_for(slate.platform, slate.sport).lineup_size
    )
    cap = 85.0 if slate.contest_format == ContestFormat.SINGLE_GAME else 45.0
    normalized = _scale_with_cap(corrected, roster_size * 100.0, cap=cap)
    return tuple(
        replace(item, projected_ownership=round(normalized[item.platform_id], 2))
        if item.platform_id in normalized else item
        for item in projections
    )


def estimate_nfl_ownership(
    slate: Slate,
    projections: tuple[Projection, ...],
) -> tuple[Projection, ...]:
    if slate.contest_format == ContestFormat.SINGLE_GAME:
        return estimate_nfl_showdown_ownership(slate, projections)
    return estimate_nfl_classic_ownership(slate, projections)


def estimate_nfl_classic_ownership(
    slate: Slate,
    projections: tuple[Projection, ...],
) -> tuple[Projection, ...]:
    """Estimate NFL Classic any-slot ownership as a conservative leverage proxy."""
    if slate.sport != Sport.NFL or slate.contest_format != ContestFormat.CLASSIC:
        return projections
    players = {player.platform_id: player for player in slate.players}
    eligible = tuple(
        item for item in projections
        if item.platform_id in players and item.projected_points > 0
    )
    if not eligible or all(item.projected_ownership is not None for item in eligible):
        return projections

    points = _percentile_ranks({item.platform_id: item.projected_points for item in eligible})
    values = _percentile_ranks({
        item.platform_id: item.projected_points
        / max(1, players[item.platform_id].salary / 1000)
        for item in eligible
    })
    ceilings = _percentile_ranks({
        item.platform_id: item.p90 or item.ceiling or item.projected_points
        for item in eligible
    })
    salaries = _percentile_ranks({
        item.platform_id: float(players[item.platform_id].salary) for item in eligible
    })
    position_scores: dict[str, float] = {}
    by_position: dict[Position, dict[str, float]] = defaultdict(dict)
    for item in eligible:
        player = players[item.platform_id]
        by_position[player.primary_position][item.platform_id] = item.projected_points
    for position_values in by_position.values():
        position_scores.update(_percentile_ranks(position_values))

    missing = tuple(item for item in eligible if item.projected_ownership is None)
    weights = {
        item.platform_id: math.exp(
            NFL_CLASSIC_OWNERSHIP_TEMPERATURE * (
                1.55 * points[item.platform_id]
                + 1.15 * values[item.platform_id]
                + .55 * ceilings[item.platform_id]
                + .25 * salaries[item.platform_id]
                + .45 * position_scores[item.platform_id]
            )
        )
        for item in missing
    }
    roster_slots = classic_rules_for(slate.platform, slate.sport).lineup_size
    provided_total = sum(
        item.projected_ownership or 0 for item in eligible
        if item.projected_ownership is not None
    )
    ownership = _scale_with_cap(
        weights, max(0.0, roster_slots * 100.0 - provided_total), cap=45.0
    )
    return tuple(
        item if item.projected_ownership is not None else replace(
            item, projected_ownership=round(ownership.get(item.platform_id, 0), 2)
        )
        for item in projections
    )


def estimate_nfl_showdown_ownership(
    slate: Slate,
    projections: tuple[Projection, ...],
) -> tuple[Projection, ...]:
    """Estimate any-roster-slot ownership when no external forecast exists.

    The estimate is deliberately slate-relative and conservative. It ranks
    projection, value, salary, upper range, and position strength, then scales
    ownership to the exact number of roster slots filled by the field. This is
    a duplication-risk proxy, not reported or sportsbook-derived ownership.
    Existing uploaded ownership values are never overwritten.
    """
    if (
        slate.sport != Sport.NFL
        or slate.contest_format != ContestFormat.SINGLE_GAME
    ):
        return projections

    players = {
        player.platform_id: player
        for player in slate.players
        if player.platform_id
    }
    eligible = tuple(
        projection for projection in projections
        if projection.platform_id in players and projection.projected_points > 0
    )
    if not eligible or all(item.projected_ownership is not None for item in eligible):
        return projections

    points = _percentile_ranks({
        item.platform_id: item.projected_points for item in eligible
    })
    values = _percentile_ranks({
        item.platform_id: item.projected_points
        / max(1, players[item.platform_id].salary / 1000)
        for item in eligible
    })
    salaries = _percentile_ranks({
        item.platform_id: float(players[item.platform_id].salary)
        for item in eligible
    })
    ceilings = _percentile_ranks({
        item.platform_id: item.p90 or item.ceiling or item.projected_points
        for item in eligible
    })
    position_scores: dict[str, float] = {}
    by_position: dict[Position, dict[str, float]] = defaultdict(dict)
    for item in eligible:
        player = players[item.platform_id]
        by_position[player.primary_position][item.platform_id] = item.projected_points
    for position_values in by_position.values():
        position_scores.update(_percentile_ranks(position_values))

    missing = tuple(item for item in eligible if item.projected_ownership is None)
    weights = {
        item.platform_id: math.exp(
            NFL_SHOWDOWN_OWNERSHIP_TEMPERATURE * (
                1.65 * points[item.platform_id]
                + 1.20 * values[item.platform_id]
                + .35 * salaries[item.platform_id]
                + .70 * ceilings[item.platform_id]
                + .35 * position_scores[item.platform_id]
            )
        )
        for item in missing
    }
    roster_slots = single_game_rules_for(slate.platform).lineup_size
    provided_total = sum(
        item.projected_ownership or 0 for item in eligible
        if item.projected_ownership is not None
    )
    ownership = _scale_with_cap(
        weights, max(0.0, roster_slots * 100.0 - provided_total), cap=85.0
    )
    return tuple(
        item if item.projected_ownership is not None else replace(
            item,
            projected_ownership=round(ownership.get(item.platform_id, 0.0), 2),
        )
        for item in projections
    )


def _percentile_ranks(values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(values.items(), key=lambda item: (item[1], item[0]))
    denominator = max(1, len(ordered) - 1)
    return {
        key: index / denominator
        for index, (key, _) in enumerate(ordered)
    }


def _scale_with_cap(
    weights: dict[str, float], target: float, *, cap: float
) -> dict[str, float]:
    remaining = set(weights)
    result: dict[str, float] = {}
    remaining_target = min(target, cap * len(weights))
    while remaining:
        total_weight = sum(weights[key] for key in remaining)
        if total_weight <= 0:
            equal = remaining_target / len(remaining)
            result.update({key: equal for key in remaining})
            break
        newly_capped = {
            key for key in remaining
            if remaining_target * weights[key] / total_weight >= cap
        }
        if not newly_capped:
            result.update({
                key: remaining_target * weights[key] / total_weight
                for key in remaining
            })
            break
        for key in newly_capped:
            result[key] = cap
            remaining_target -= cap
        remaining -= newly_capped
    return result
