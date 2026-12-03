"""Offline simulation of receiving opportunity under alternative rotations."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from random import Random


@dataclass(frozen=True)
class ReceivingRole:
    route_share: float
    targets_per_route: float

    def __post_init__(self) -> None:
        for value in (self.route_share, self.targets_per_route):
            if not 0 <= value <= 1:
                raise ValueError("Receiving rates must be between 0 and 1")


@dataclass(frozen=True)
class PassingScenario:
    weight: float
    dropbacks: Sequence[int]
    roles: Mapping[str, ReceivingRole]
    other_target_weight: float


@dataclass(frozen=True)
class ReceivingOutcome:
    dropbacks: int
    routes: Mapping[str, int]
    targets: Mapping[str, int]


def simulate_receiving_opportunity(
    scenarios: Sequence[PassingScenario],
    inactive: frozenset[str] = frozenset(),
    *,
    draws: int = 5000,
    seed: int = 0,
) -> list[ReceivingOutcome]:
    """Sample a team scenario, then allocate targets from its shared dropback budget.

    The residual weight covers unmodeled players and plays without a target.
    All rates and scenario weights must be supplied from pregame inputs.
    """
    if draws < 1 or not scenarios:
        raise ValueError("Provide at least one scenario and one draw")
    weights = []
    for scenario in scenarios:
        if not isfinite(scenario.weight) or scenario.weight < 0:
            raise ValueError("Scenario weights must be finite and nonnegative")
        if not scenario.dropbacks or any(
            not isinstance(count, int) or count < 0 for count in scenario.dropbacks
        ):
            raise ValueError("Provide nonnegative integer dropback samples")
        if not isfinite(scenario.other_target_weight) or scenario.other_target_weight <= 0:
            raise ValueError("A positive residual target weight is required")
        weights.append(scenario.weight)
    if not isfinite(sum(weights)) or sum(weights) <= 0:
        raise ValueError("Scenario weights must have a finite positive sum")

    players = sorted(inactive.union(*(scenario.roles for scenario in scenarios)))
    random = Random(seed)
    outcomes = []
    for scenario in random.choices(scenarios, weights=weights, k=draws):
        dropbacks = random.choice(scenario.dropbacks)
        outcomes.append(_draw_receiving(scenario, dropbacks, players, inactive, random))
    return outcomes


def _draw_receiving(
    scenario: PassingScenario,
    dropbacks: int,
    players: Sequence[str],
    inactive: frozenset[str],
    random: Random,
) -> ReceivingOutcome:
    roles = {player: scenario.roles[player] for player in players
             if player in scenario.roles and player not in inactive}
    routes = dict.fromkeys(players, 0)
    targets = dict.fromkeys(players, 0)
    for _ in range(dropbacks):
        runners = [
            player for player, role in roles.items()
            if random.random() < role.route_share
        ]
        for player in runners:
            routes[player] += 1
        target = random.choices(
            [*runners, None],
            weights=[*(roles[player].targets_per_route for player in runners),
                     scenario.other_target_weight],
        )[0]
        if target is not None:
            targets[target] += 1
    return ReceivingOutcome(dropbacks, routes, targets)
