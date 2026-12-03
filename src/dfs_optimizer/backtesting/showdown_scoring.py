"""Score offline Showdown workload draws on a shared set of simulated games."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from random import Random
from statistics import mean

from dfs_optimizer.models import OffensiveStatLine, Platform
from dfs_optimizer.optimization.single_game import OptimizedSingleGameLineup
from dfs_optimizer.rules.scoring import nfl_scoring_for

from .showdown_workload import GameWorkloadOutcome, TeamWorkloadOutcome


@dataclass(frozen=True)
class PlayerEfficiency:
    catch_probability: float = 0
    yards_per_catch: float = 0
    receiving_td_per_catch: float = 0
    yards_per_carry: float = 0
    rushing_td_per_carry: float = 0
    goal_line_td_per_carry: float = 0

    def __post_init__(self) -> None:
        if any(not 0 <= rate <= 1 for rate in (
            self.catch_probability, self.receiving_td_per_catch,
            self.rushing_td_per_carry, self.goal_line_td_per_carry,
        )):
            raise ValueError("Efficiency probabilities must be between zero and one")
        if any(not isfinite(rate) for rate in (self.yards_per_catch, self.yards_per_carry)):
            raise ValueError("Yardage rates must be finite")


@dataclass(frozen=True)
class TeamEfficiency:
    quarterback_id: str
    players: Mapping[str, PlayerEfficiency]
    residual_receiving: PlayerEfficiency
    interception_per_incomplete: float = 0

    def __post_init__(self) -> None:
        if not 0 <= self.interception_per_incomplete <= 1:
            raise ValueError("Interception probability must be between zero and one")


@dataclass(frozen=True)
class ScoredLineup:
    lineup: OptimizedSingleGameLineup
    mean_points: float
    p90_points: float
    probability_reaching_threshold: float


def _receiving(targets, profile, random):
    catches = sum(random.random() < profile.catch_probability for _ in range(targets))
    touchdowns = sum(random.random() < profile.receiving_td_per_catch for _ in range(catches))
    return catches, catches * profile.yards_per_catch, touchdowns


def _team_stat_lines(workload: TeamWorkloadOutcome, efficiency: TeamEfficiency, random: Random):
    receiving = workload.receiving
    missing = {
        player for player, count in receiving.targets.items() if count
    } | {
        player for player, count in workload.carries.items() if count
    }
    if missing - efficiency.players.keys():
        raise ValueError(f"Missing efficiency for {sorted(missing - efficiency.players.keys())}")

    available = receiving.dropbacks - sum(receiving.targets.values())
    residual_catches, passing_yards, passing_tds = _receiving(
        available, efficiency.residual_receiving, random
    )
    total_catches = residual_catches
    player_stats = {}
    for player, profile in efficiency.players.items():
        catches, receiving_yards, receiving_tds = _receiving(
            receiving.targets.get(player, 0), profile, random
        )
        passing_yards += receiving_yards
        passing_tds += receiving_tds
        total_catches += catches
        carries = workload.carries.get(player, 0)
        goal_line = workload.goal_line_carries.get(player, 0)
        rushing_tds = sum(
            random.random() < profile.rushing_td_per_carry for _ in range(carries - goal_line)
        ) + sum(random.random() < profile.goal_line_td_per_carry for _ in range(goal_line))
        player_stats[player] = {
            "receptions": catches, "receiving_yards": receiving_yards,
            "receiving_touchdowns": receiving_tds, "rushing_yards": carries * profile.yards_per_carry,
            "rushing_touchdowns": rushing_tds,
        }

    interceptions = sum(
        random.random() < efficiency.interception_per_incomplete
        for _ in range(receiving.dropbacks - total_catches)
    )
    player_stats.setdefault(efficiency.quarterback_id, {}).update(
        passing_yards=passing_yards, passing_touchdowns=passing_tds, interceptions_thrown=interceptions
    )
    return {player: OffensiveStatLine(**stats) for player, stats in player_stats.items()}


def score_showdown_draws(
    workloads: Sequence[GameWorkloadOutcome],
    away: TeamEfficiency,
    home: TeamEfficiency,
    platform: Platform,
    *,
    specialist_points: Sequence[Mapping[str, float]] | None = None,
    seed: int = 0,
) -> list[dict[str, float]]:
    """Score one offensive outcome per draw and accept optional aligned K/DST points."""
    if specialist_points is not None and len(specialist_points) != len(workloads):
        raise ValueError("Specialist scores must align with workload draws")
    if ({away.quarterback_id, *away.players} & {home.quarterback_id, *home.players}):
        raise ValueError("Player IDs must be unique across teams")

    random = Random(seed)
    scoring = nfl_scoring_for(platform)
    results = []
    for index, workload in enumerate(workloads):
        stats = _team_stat_lines(workload.away, away, random)
        stats.update(_team_stat_lines(workload.home, home, random))
        points = {player: scoring.score_offense(line) for player, line in stats.items()}
        if specialist_points is not None:
            extras = specialist_points[index]
            if points.keys() & extras.keys() or any(not isfinite(value) for value in extras.values()):
                raise ValueError("Specialist points must be finite and must use separate player IDs")
            points.update(extras)
        results.append(points)
    return results


def rank_showdown_lineups(
    lineups: Sequence[OptimizedSingleGameLineup],
    draws: Sequence[Mapping[str, float]],
    *,
    points_threshold: float,
) -> list[ScoredLineup]:
    """Rank by probability of clearing a common score, then P90 and mean."""
    if not draws or not isfinite(points_threshold):
        raise ValueError("Provide score draws and a finite threshold")

    results = []
    for lineup in lineups:
        entries = [(entry.player.platform_id, entry.point_multiplier) for entry in lineup.entries]
        if not entries:
            raise ValueError("Candidate lineups must contain entries")
        try:
            points = sorted(sum(draw[player] * multiplier for player, multiplier in entries) for draw in draws)
        except KeyError as exc:
            raise ValueError(f"No simulated score for lineup player {exc.args[0]}") from exc
        results.append(ScoredLineup(
            lineup, mean(points), points[(9 * len(points) - 1) // 10],
            mean(point >= points_threshold for point in points),
        ))
    return sorted(results, key=lambda row: (row.probability_reaching_threshold, row.p90_points,
                                            row.mean_points), reverse=True)
