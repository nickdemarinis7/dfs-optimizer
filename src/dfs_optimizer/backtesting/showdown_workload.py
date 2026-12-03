"""Joint game-script and player-workload draws for offline Showdown evaluation."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite
from random import Random

from .receiver_simulation import PassingScenario, ReceivingOutcome, ReceivingRole, _draw_receiving


@dataclass(frozen=True)
class TeamVolume:
    dropbacks: int
    rush_attempts: int
    goal_line_attempts: int = 0

    def __post_init__(self) -> None:
        if any(not isinstance(value, int) or value < 0
               for value in (self.dropbacks, self.rush_attempts, self.goal_line_attempts)):
            raise ValueError("Play counts must be nonnegative integers")
        if self.goal_line_attempts > self.rush_attempts:
            raise ValueError("Goal-line carries must fit within rush attempts")


@dataclass(frozen=True)
class TeamWorkload:
    receiving_roles: Mapping[str, ReceivingRole]
    carry_weights: Mapping[str, float]
    other_target_weight: float
    other_carry_weight: float
    goal_line_weights: Mapping[str, float] = field(default_factory=dict)

    other_goal_line_carry_weight: float | None = None

    def __post_init__(self) -> None:
        if any(not isfinite(value) or value <= 0
               for value in (self.other_target_weight, self.other_carry_weight,
                             self.goal_line_residual)):
            raise ValueError("Residual weights must be finite and positive")
        if any(not isfinite(value) or value < 0 for weights in (self.carry_weights, self.goal_line_weights) for value in weights.values()):
            raise ValueError("Carry weights must be finite and nonnegative")


    @property
    def goal_line_residual(self) -> float:
        if self.other_goal_line_carry_weight is None:
            return self.other_carry_weight
        return self.other_goal_line_carry_weight


@dataclass(frozen=True)
class GameScript:
    name: str
    weight: float
    volume_samples: Sequence[tuple[TeamVolume, TeamVolume]]
    away: TeamWorkload
    home: TeamWorkload

    def __post_init__(self) -> None:
        if not self.volume_samples or not isfinite(self.weight) or self.weight < 0:
            raise ValueError("Each script needs paired volumes and a nonnegative finite weight")


@dataclass(frozen=True)
class TeamWorkloadOutcome:
    receiving: ReceivingOutcome
    rush_attempts: int
    carries: Mapping[str, int]
    other_carries: int
    goal_line_carries: Mapping[str, int] = field(default_factory=dict)
    other_goal_line_carries: int = 0


@dataclass(frozen=True)
class GameWorkloadOutcome:
    script: str
    away: TeamWorkloadOutcome
    home: TeamWorkloadOutcome


def _draw_team(
    model: TeamWorkload,
    volume: TeamVolume,
    players: Sequence[str],
    inactive: frozenset[str],
    random: Random,
) -> TeamWorkloadOutcome:
    passing = PassingScenario(1, (volume.dropbacks,), model.receiving_roles, model.other_target_weight)
    receiving = _draw_receiving(passing, volume.dropbacks, players, inactive, random)
    ordinary, other = _draw_carries(
        model.carry_weights, model.other_carry_weight, players, inactive,
        volume.rush_attempts - volume.goal_line_attempts, random,
    )
    goal_line, other_goal_line = _draw_carries(
        model.goal_line_weights or model.carry_weights, model.goal_line_residual,
        players, inactive, volume.goal_line_attempts, random,
    )
    carries = {player: ordinary[player] + goal_line[player] for player in players}
    return TeamWorkloadOutcome(
        receiving, volume.rush_attempts, carries, other + other_goal_line,
        goal_line, other_goal_line,
    )


def _draw_carries(weights, residual, players, inactive, attempts, random):
    rushers = [player for player in players if player not in inactive and weights.get(player, 0) > 0]
    carries = dict.fromkeys(players, 0)
    other = 0
    for player in random.choices(
        [*rushers, None], weights=[*(weights[player] for player in rushers), residual], k=attempts
    ):
        if player is None:
            other += 1
        else:
            carries[player] += 1
    return carries, other


def simulate_showdown_workload(
    scripts: Sequence[GameScript],
    *,
    inactive_away: frozenset[str] = frozenset(),
    inactive_home: frozenset[str] = frozenset(),
    draws: int = 5000,
    seed: int = 0,
) -> list[GameWorkloadOutcome]:
    """Draw both teams from one paired volume sample and allocate their work."""
    weights = [script.weight for script in scripts]
    if draws < 1 or not isfinite(sum(weights)) or sum(weights) <= 0:
        raise ValueError("Provide positive draw count and positive finite total script weight")
    away_players = sorted(inactive_away.union(
        *(model for script in scripts for model in (script.away.receiving_roles, script.away.carry_weights, script.away.goal_line_weights))
    ))
    home_players = sorted(inactive_home.union(
        *(model for script in scripts for model in (script.home.receiving_roles, script.home.carry_weights, script.home.goal_line_weights))
    ))
    random = Random(seed)
    outcomes = []
    for script in random.choices(scripts, weights=weights, k=draws):
        away_volume, home_volume = random.choice(script.volume_samples)
        outcomes.append(GameWorkloadOutcome(
            script.name,
            _draw_team(script.away, away_volume, away_players, inactive_away, random),
            _draw_team(script.home, home_volume, home_players, inactive_home, random),
        ))
    return outcomes
