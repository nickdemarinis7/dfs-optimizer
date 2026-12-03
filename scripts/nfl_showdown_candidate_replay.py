"""Replay a single optional Showdown portfolio swap using paired pre-lock archives."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from datetime import datetime
from itertools import combinations
from pathlib import Path
from statistics import mean
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from nfl_showdown_scoring_replay import archived_inputs
from retrospective_showdown import _field_scores, _normalized
from dfs_optimizer.backtesting import import_player_results_content
from dfs_optimizer.importers import match_projections
from dfs_optimizer.optimization.single_game import OptimizedSingleGameLineup, SingleGameEntry
from dfs_optimizer.rules import single_game_rules_for
from dfs_optimizer.services.projections import historical_data_paths
from dfs_optimizer.services.run_history import restore_run
from dfs_optimizer.services.showdown_game_context import load_showdown_game_context
from dfs_optimizer.services.showdown_simulation import _simulate_points


def roster(lineup):
    return frozenset(entry.player.platform_id for entry in lineup.entries)


def captain(lineup):
    return lineup.entries[0].player.platform_id


def permitted(portfolio, attempt):
    rosters = [roster(lineup) for lineup in portfolio]
    settings = attempt["settings"]
    appearances = Counter(pid for ids in rosters for pid in ids)
    captains = Counter(captain(lineup) for lineup in portfolio)
    caps = attempt["maximum_player_appearances_by_id"]
    return (
        all(len(left - right) >= attempt["minimum_unique_players"]
            for left, right in combinations(rosters, 2))
        and max(l.projected_points for l in portfolio) - min(l.projected_points for l in portfolio)
        <= attempt["joint_options"]["maximum_median_spread"]
        and all(count <= caps.get(pid, 0) for pid, count in appearances.items())
        and all(count <= attempt["maximum_multiplier_appearances"] for count in captains.values())
        and set(settings["required_portfolio_player_ids"]) <= appearances.keys()
        and all(set(settings["locked_player_ids"]) <= ids for ids in rosters)
    )


def legal_swaps(standard, candidates, attempt):
    projection_floor = min(lineup.projected_points for lineup in standard)
    baseline_keys = {(captain(lineup), roster(lineup)) for lineup in standard}
    for candidate in candidates:
        key = captain(candidate), roster(candidate)
        if key in baseline_keys or candidate.projected_points < projection_floor:
            continue
        for index in range(len(standard)):
            portfolio = (*standard[:index], candidate, *standard[index + 1:])
            if permitted(portfolio, attempt):
                yield index, candidate, portfolio


def choose_swap(standard, candidates, draws, attempt, *, target_bonus=0):
    threshold = max(lineup.projected_points for lineup in standard) + target_bonus

    def hits(lineup):
        return frozenset(
            index for index, draw in enumerate(draws)
            if sum(draw[entry.player.platform_id] * entry.point_multiplier
                   for entry in lineup.entries) >= threshold
        )

    standard_hits = [hits(lineup) for lineup in standard]
    baseline_probability = len(frozenset.union(*standard_hits)) / len(draws)
    best = standard, baseline_probability
    candidate_hits = {}
    for index, candidate, portfolio in legal_swaps(standard, candidates, attempt):
        key = captain(candidate), roster(candidate)
        if key not in candidate_hits:
            candidate_hits[key] = hits(candidate)
        probability = len(candidate_hits[key].union(
            *(values for slot, values in enumerate(standard_hits) if slot != index)
        )) / len(draws)
        if probability >= baseline_probability + .02 and probability > best[1]:
            best = portfolio, probability
    return best[0], threshold, baseline_probability, best[1]


def archive_attempt(path):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    generation = manifest["settings"]["showdown_generation"]
    attempt = generation["attempts"][generation["selected_attempt_index"]]
    return manifest, attempt


def comparable_attempt(attempt):
    return {
        **{key: attempt[key] for key in (
            "selector", "minimum_unique_players", "maximum_player_appearances_by_id",
            "maximum_multiplier_appearances", "joint_options",
        )},
        **{key: {name: value for name, value in attempt[key].items() if name != "simulated_objectives"}
           if attempt[key] is not None else None for key in ("settings", "special_teams_settings")},
    }


def restore_candidates(slate, projections, trace, minimum_p90):
    """Recover optimizer-built candidates from the archived joint selector trace."""
    rules = single_game_rules_for(slate.platform)
    players = {player.platform_id: player for player in slate.players}
    matches = match_projections(slate, projections).by_player_id
    candidates = {}
    for row in trace["candidates"]:
        ids = row["player_ids"]
        if row["p90"] < minimum_p90:
            continue
        if len(ids) != rules.lineup_size or len(set(ids)) != len(ids):
            raise ValueError("Archived candidate has an invalid roster")
        entries = tuple(
            SingleGameEntry(
                rules.multiplier_slot if index == 0 else f"FLEX{index}",
                players[pid], matches[pid],
                (players[pid].multiplier_salary or players[pid].salary) if index == 0 else players[pid].salary,
                rules.multiplier if index == 0 else 1.0,
            )
            for index, pid in enumerate(ids)
        )
        salary = sum(entry.salary for entry in entries)
        projected = sum(entry.projected_points for entry in entries)
        if salary > rules.salary_cap or abs(projected - row["projection"]) > 1e-6:
            raise ValueError("Archived candidate salary or projection does not match the slate")
        lineup = OptimizedSingleGameLineup(entries, salary, projected, rules.salary_cap)
        candidates.setdefault((captain(lineup), roster(lineup)), lineup)
    return tuple(candidates.values())


def replay(standard_path, experimental_path, standings=None):
    standard_manifest, attempt = archive_attempt(standard_path)
    experimental_manifest, candidate_attempt = archive_attempt(experimental_path)
    if (
        standard_manifest["slate_id"] != experimental_manifest["slate_id"]
        or standard_manifest["input_snapshots"] != experimental_manifest["input_snapshots"]
        or attempt["selector"] != "joint"
        or comparable_attempt(attempt) != comparable_attempt(candidate_attempt)
        or not experimental_manifest["settings"]["experimental_showdown_workload"]["used_for_construction"]
    ):
        raise ValueError("Supply comparable standard and experimental run archives")
    with ZipFile(standard_path) as standard_archive, ZipFile(experimental_path) as experimental_archive:
        if standard_archive.read("projections.csv") != experimental_archive.read("projections.csv"):
            raise ValueError("Run archives must share baseline projections")
    standard_record, (weekly, teams, schedule) = archived_inputs(standard_path)
    experimental_record, _ = archived_inputs(experimental_path)
    slate, projections, standard, _, settings = restore_run(standard_record)
    _, _, candidates, _, _ = restore_run(experimental_record)
    if len(standard) != 3 or not permitted(standard, attempt):
        raise ValueError("Expected a legal three-lineup standard portfolio")

    season, week = settings["nfl_target_season"], settings["nfl_target_week"]
    game, = [row for row in schedule if row["season"] == str(season) and row["week"] == str(week)
             and slate.teams == {row["away_team"], row["home_team"]}]
    kickoff = datetime.fromisoformat(f"{game['gameday']}T{game['gametime']}").replace(
        tzinfo=ZoneInfo("America/New_York")
    )
    if max(standard_record.created_at, experimental_record.created_at) >= kickoff:
        raise ValueError("Both archives must precede kickoff")
    context = load_showdown_game_context(
        historical_data_paths(season), slate, season, week, schedule_rows=schedule,
        as_of=min(standard_record.created_at, experimental_record.created_at),
    )
    standard_trace = settings["showdown_candidate_diagnostics"][attempt["candidate_diagnostics_index"]]
    candidate_trace = experimental_manifest["settings"]["showdown_candidate_diagnostics"][
        candidate_attempt["candidate_diagnostics_index"]
    ]
    eligible_keys = {
        (row["player_ids"][0], frozenset(row["player_ids"]))
        for row in candidate_trace["candidates"] if row["p90"] >= standard_trace["minimum_p90"]
    }
    eligible = [lineup for lineup in candidates if (captain(lineup), roster(lineup)) in eligible_keys]
    projected = {p.platform_id: p.projected_points for p in projections}
    draws, _ = _simulate_points(
        slate, projections, projected, weekly, teams, week,
        frozenset(attempt["settings"]["excluded_player_ids"]), draws=3000, context=context,
    )
    expanded = restore_candidates(slate, projections, candidate_trace, standard_trace["minimum_p90"])
    selected, threshold, standard_probability, selected_probability = choose_swap(
        tuple(standard), eligible, draws, attempt,
    )

    expanded_selected, _, _, expanded_probability = choose_swap(
        tuple(standard), expanded, draws, attempt,
    )

    upper_tail, upper_target, tail_standard, tail_selected = choose_swap(
        tuple(standard), expanded, draws, attempt, target_bonus=20,
    )

    def rosters(lineups):
        return [[entry.player.name for entry in lineup.entries] for lineup in lineups]

    pregame = {
        "threshold": threshold,
        "standard_probability": standard_probability,
        "selected_probability": selected_probability,
        "candidates_above_p90_floor": len(eligible),
        "swaps": sum(a != b for a, b in zip(standard, selected, strict=True)),
        "expanded_candidates_above_p90_floor": len(expanded),
        "expanded_probability": expanded_probability,
        "expanded_swaps": sum(a != b for a, b in zip(standard, expanded_selected, strict=True)),
        "upper_tail_target": upper_target,
        "upper_tail_probabilities": [tail_standard, tail_selected],
        "upper_tail_rosters": rosters(upper_tail),
        "simulation_inputs": context.sources,
    }
    if standings is None:
        return pregame

    content = standings.read_bytes()
    field = sorted(round(score, 2) for score in _field_scores(content, standings.name))
    actual = {_normalized(row.name): row.fantasy_points
              for row in import_player_results_content(content, standings.name)}

    def outcome(lineups):
        scores = [round(sum(actual[_normalized(entry.player.name)] * entry.point_multiplier
                            for entry in lineup.entries), 2) for lineup in lineups]
        rank = 1 + len(field) - bisect_right(field, max(scores))
        return {"scores": scores, "rosters": rosters(lineups),
                "average": round(mean(scores), 2), "best_rank": rank,
                "best_top_percent": round(100 * rank / len(field), 2)}

    scorable_swaps = []
    unscorable = 0
    for _, candidate, portfolio in legal_swaps(tuple(standard), expanded, attempt):
        if any(_normalized(entry.player.name) not in actual for entry in candidate.entries):
            unscorable += 1
            continue
        scorable_swaps.append(outcome(portfolio))
    standard_outcome = outcome(standard)
    hindsight = min([standard_outcome, *scorable_swaps],
                    key=lambda item: (item["best_rank"], -item["average"]))

    return {
        **pregame,
        "standard": standard_outcome,
        "swap_trial": outcome(selected),
        "expanded_swap_trial": outcome(expanded_selected),
        "upper_tail_trial": outcome(upper_tail),
        "hindsight_best": hindsight,
        "scorable_swaps": len(scorable_swaps),
        "unscorable_swaps": unscorable,
        "experimental": outcome(candidates),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("standard", type=Path)
    parser.add_argument("experimental", type=Path)
    parser.add_argument("standings", type=Path, nargs="?")
    args = parser.parse_args()
    print(json.dumps(replay(args.standard, args.experimental, args.standings), indent=2))
