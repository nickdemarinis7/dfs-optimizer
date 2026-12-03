"""Compare pregame Showdown workload draws with observed usage for selected players."""

import argparse
import csv
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

from nfl_showdown_candidate_replay import archive_attempt
from nfl_showdown_scoring_replay import archived_inputs
from nfl_showdown_workload_replay import read_rows

from dfs_optimizer.backtesting import import_player_results_content
from dfs_optimizer.services.projections import historical_data_paths
from dfs_optimizer.services.run_history import restore_run
from dfs_optimizer.services.showdown_game_context import load_showdown_game_context
from dfs_optimizer.services.showdown_simulation import name_without_suffix, simulate_showdown_opportunities


def audit(archive, standings, cache, draws):
    if draws < 1:
        raise ValueError("Use at least one workload draw")
    record, (weekly, teams, schedule) = archived_inputs(archive)
    slate, projections, lineups, _, settings = restore_run(record)
    season, week = settings["nfl_target_season"], settings["nfl_target_week"]
    game, = [row for row in schedule if row["season"] == str(season) and row["week"] == str(week)
             and slate.teams == {row["away_team"], row["home_team"]}]
    kickoff = datetime.fromisoformat(f"{game['gameday']}T{game['gametime']}").replace(
        tzinfo=ZoneInfo("America/New_York")
    )
    if record.created_at >= kickoff:
        raise ValueError("The run archive must precede kickoff")
    _, attempt = archive_attempt(archive)
    context = load_showdown_game_context(
        historical_data_paths(season, cache), slate, season, week, schedule_rows=schedule,
        as_of=record.created_at, refresh_play_by_play=False,
    )
    samples, efficiency = simulate_showdown_opportunities(
        slate, projections, weekly, teams, week, attempt["settings"]["excluded_player_ids"],
        draws=draws, context=context,
    )
    game_id = game["game_id"]
    observed = {(row["team"], name_without_suffix(row["player_display_name"])): row
                for row in read_rows(cache / f"players_{season}.csv") if row["game_id"] == game_id}
    snaps = {(row["team"], name_without_suffix(row["player"])): int(row["offense_snaps"] or 0)
             for row in read_rows(cache / f"snap_counts_{season}.csv") if row["game_id"] == game_id}
    actual_points = {name_without_suffix(row.name): row.fantasy_points
                     for row in import_player_results_content(standings.read_bytes(), standings.name)}
    if not observed:
        print(f"No weekly player results in the local cache for {game_id}.", file=sys.stderr)
    exposure = Counter(entry.player.platform_id for lineup in lineups for entry in lineup.entries)
    for team, side, rates in zip(sorted(slate.teams), ("away", "home"), efficiency, strict=True):
        for player in slate.players:
            pid = player.platform_id
            if player.team != team or pid not in exposure:
                continue
            name = name_without_suffix(player.name)
            key = team, name
            actual = observed.get(key, {})
            result = {
                "game": game_id, "player": player.name, "team": team,
                "lineups": exposure[pid], "offensive_snaps": snaps.get(key, ""),
                "actual_points": actual_points.get(name, ""),
            }
            for metric in ("targets", "carries"):
                result[f"actual_{metric}"] = actual.get(metric, "")
                if pid in rates.players:
                    counts = sorted(
                        getattr(getattr(sample, side).receiving if metric == "targets"
                                else getattr(sample, side), metric).get(pid, 0)
                        for sample in samples
                    )
                    result[f"expected_{metric}"] = round(mean(counts), 2)
                    result[f"{metric}_p10"] = counts[(draws - 1) // 10]
                    result[f"{metric}_p90"] = counts[9 * (draws - 1) // 10]
            yield result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("standings", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("data/cache"))
    parser.add_argument("--draws", type=int, default=3000)
    args = parser.parse_args()
    writer = csv.DictWriter(sys.stdout, [
        "game", "player", "team", "lineups", "offensive_snaps", "actual_points",
        *(column for metric in ("targets", "carries") for column in (
            f"expected_{metric}", f"{metric}_p10", f"{metric}_p90", f"actual_{metric}",
        )),
    ])
    rows = list(audit(args.archive, args.standings, args.cache, args.draws))
    writer.writeheader()
    writer.writerows(rows)
