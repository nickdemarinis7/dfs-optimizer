"""Offline play-call estimates conditioned on quarter and score."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from random import Random

from .showdown_workload import TeamVolume


def _margin_bucket(score_margin: int) -> int:
    return (score_margin >= 9) - (score_margin <= -9)


@dataclass(frozen=True)
class ScoreState:
    quarter: int
    score_margin: int
    plays: int

    def __post_init__(self) -> None:
        if self.quarter not in (1, 2, 3, 4) or self.plays < 0:
            raise ValueError("Use a regulation quarter and a nonnegative play count")


@dataclass(frozen=True)
class PlayCallingModel:
    overall_run_rate: float
    quarter_run_rates: Mapping[int, float]
    state_run_rates: Mapping[tuple[int, int], float]

    def run_rate(self, quarter: int, score_margin: int) -> float:
        return self.state_run_rates.get(
            (quarter, _margin_bucket(score_margin)),
            self.quarter_run_rates.get(quarter, self.overall_run_rate),
        )

    def draw_volume(self, path: Iterable[ScoreState], random: Random) -> TeamVolume:
        """Convert pregame score-path assumptions into called runs and dropbacks."""
        runs = dropbacks = 0
        for state in path:
            rate = self.run_rate(state.quarter, state.score_margin)
            called_runs = sum(random.random() < rate for _ in range(state.plays))
            runs += called_runs
            dropbacks += state.plays - called_runs
        return TeamVolume(dropbacks, runs)


def fit_play_calling(
    plays: Iterable[tuple[int, int, bool]], *, prior_plays: int = 50
) -> PlayCallingModel:
    """Fit from earlier games using (quarter, pre-play margin, called run) rows."""
    if prior_plays < 0:
        raise ValueError("prior_plays must be nonnegative")
    counts = Counter()
    runs = Counter()
    quarter_counts = Counter()
    quarter_runs = Counter()
    for quarter, margin, called_run in plays:
        if quarter not in (1, 2, 3, 4):
            continue
        key = quarter, _margin_bucket(margin)
        counts[key] += 1
        runs[key] += called_run
        quarter_counts[quarter] += 1
        quarter_runs[quarter] += called_run
    if not counts:
        raise ValueError("Provide regulation plays to fit play calling")
    overall = sum(runs.values()) / sum(counts.values())
    quarter_rates = {quarter: quarter_runs[quarter] / count for quarter, count in quarter_counts.items()}
    state_rates = {
        key: (runs[key] + prior_plays * quarter_rates[key[0]]) / (count + prior_plays)
        for key, count in counts.items()
    }
    return PlayCallingModel(overall, quarter_rates, state_rates)


def fit_team_play_calling(
    plays: Iterable[tuple[int, int, bool]],
    league: PlayCallingModel,
    *,
    prior_plays: int = 100,
) -> PlayCallingModel:
    """Shrink each team's score-state run rate toward the corresponding league rate."""
    if prior_plays <= 0:
        raise ValueError("prior_plays must be positive")
    counts = Counter()
    runs = Counter()
    for quarter, margin, called_run in plays:
        if quarter in (1, 2, 3, 4):
            key = quarter, _margin_bucket(margin)
            counts[key] += 1
            runs[key] += called_run
    rates = {
        (quarter, bucket): (
            runs[quarter, bucket] + prior_plays * league.run_rate(quarter, bucket * 9)
        ) / (counts[quarter, bucket] + prior_plays)
        for quarter in range(1, 5)
        for bucket in (-1, 0, 1)
    }
    return PlayCallingModel(league.overall_run_rate, league.quarter_run_rates, rates)
