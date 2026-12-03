"""Dated RB role chart inputs for offline Showdown scenarios."""

import csv
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from .showdown_workload import TeamWorkload


@dataclass(frozen=True)
class BackfieldRoles:
    lead: str
    third_down: str
    two_minute: str
    goal_line: str


def load_backfield_roles(path: Path, lock: datetime, *, max_age: timedelta | None = None) -> dict[str, BackfieldRoles]:
    """Use each team's latest chart observation strictly before slate lock."""
    if lock.utcoffset() is None:
        raise ValueError("Slate lock must be timezone-aware")
    latest = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            observed = datetime.fromisoformat(row["observed_at_utc"])
            team = row["team"].strip().upper()
            if observed.utcoffset() is None or not team:
                raise ValueError("Role rows require a team and a timezone-aware observation")
            if observed >= lock or (team in latest and latest[team][0] >= observed):
                continue
            if max_age is not None and lock - observed > max_age:
                continue
            latest[team] = observed, BackfieldRoles(
                *(row[key].strip() for key in ("lead", "third_down", "two_minute", "goal_line"))
            )
    return {team: roles for team, (_, roles) in latest.items()}


def apply_backfield_roles(
    model: TeamWorkload,
    roles: BackfieldRoles,
    player_ids: Mapping[str, str],
    *,
    third_down_fraction: float,
    two_minute_fraction: float,
    role_multiplier: float,
) -> TeamWorkload:
    """Reweight existing workloads for an offline trial with supplied play fractions.

    Fractions describe disjoint portions of team dropbacks. Split and unknown
    designations use historical weights. Chart names must map to existing player IDs.
    """
    if (not 0 <= third_down_fraction <= 1 or not 0 <= two_minute_fraction <= 1
            or third_down_fraction + two_minute_fraction > 1 or not 1 <= role_multiplier <= 2):
        raise ValueError("Invalid situation fractions or role multiplier")

    def boost(weights, name):
        player = player_ids.get(name) if name and name.casefold() != "split" else None
        if player in weights:
            return {**weights, player: weights[player] * role_multiplier}
        return weights

    third_down = player_ids.get(roles.third_down) if roles.third_down.casefold() != "split" else None
    two_minute = player_ids.get(roles.two_minute) if roles.two_minute.casefold() != "split" else None
    receiving = {
        player: replace(role, targets_per_route=min(1, role.targets_per_route * (
            1 + (role_multiplier - 1) * (
                third_down_fraction * (player == third_down) + two_minute_fraction * (player == two_minute)
            )
        )))
        for player, role in model.receiving_roles.items()
    }
    return replace(
        model, receiving_roles=receiving,
        carry_weights=boost(model.carry_weights, roles.lead),
        goal_line_weights=boost(model.goal_line_weights or model.carry_weights, roles.goal_line),
    )
