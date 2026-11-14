from __future__ import annotations

from dataclasses import dataclass
from math import prod

from dfs_optimizer.models import ContestFormat, Platform


DUPLICATION_MODEL_VERSION = "lineup-duplication-v1"


@dataclass(frozen=True, slots=True)
class LineupDuplicationRisk:
    score: float
    tier: str
    average_ownership: float | None
    low_owned_players: int
    salary_remaining: int
    field_probability_proxy: float | None


def estimate_lineup_duplication_risk(
    lineup,
    platform: Platform,
    contest_format: ContestFormat,
) -> LineupDuplicationRisk:
    """Estimate relative duplication pressure without pretending to know field size.

    The proxy combines the ownership concentration of the complete construction
    with salary usage. It is deliberately descriptive: it can distinguish a
    chalky, fully-spent lineup from a lower-owned construction, but it is not an
    estimate of an exact duplicate count.
    """
    ownership = tuple(
        entry.projection.projected_ownership
        for entry in lineup.entries
        if entry.projection.projected_ownership is not None
    )
    salary_remaining = max(0, lineup.salary_cap - lineup.salary)
    if not ownership:
        return LineupDuplicationRisk(
            0.0, "Unknown", None, 0, salary_remaining, None
        )

    fractions = tuple(max(0.0025, value / 100) for value in ownership)
    probability_proxy = prod(fractions)
    average = sum(ownership) / len(ownership)
    low_owned_cutoff = 8 if contest_format == ContestFormat.SINGLE_GAME else 5
    low_owned_players = sum(value < low_owned_cutoff for value in ownership)

    # Showdown ownership is naturally much higher because the field selects six
    # players from a two-team pool. Normalize the two formats before combining
    # ownership concentration with the tendency of duplicated lineups to spend
    # nearly all available salary.
    ownership_reference = (
        58.0 if contest_format == ContestFormat.SINGLE_GAME else 22.0
    )
    salary_reference = 4_000 if platform == Platform.FANDUEL else 2_500
    ownership_pressure = min(1.0, average / ownership_reference)
    salary_pressure = 1.0 - min(1.0, salary_remaining / salary_reference)
    differentiation_credit = min(0.24, low_owned_players * 0.08)
    score = max(
        0.0,
        min(
            100.0,
            100 * (
                0.72 * ownership_pressure
                + 0.28 * salary_pressure
                - differentiation_credit
            ),
        ),
    )
    tier = "High" if score >= 70 else "Medium" if score >= 45 else "Low"
    return LineupDuplicationRisk(
        round(score, 1),
        tier,
        round(average, 2),
        low_owned_players,
        salary_remaining,
        probability_proxy,
    )

