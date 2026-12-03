"""Screen recent route participation against pooled targets per team dropback."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from nfl_showdown_workload_replay import read_rows


def replay(observations, schedule, weekly_teams):
    dates = {row["game_id"]: row["gameday"] for row in schedule}
    history = defaultdict(list)
    errors = defaultdict(list)
    coverage = Counter()
    for row in sorted(observations, key=lambda row: dates[row["game_id"]]):
        game, team = row["game_id"], row["team"]
        date = dates[game]
        key = team, row["player"]
        prior = [item for item in history[key] if dates[item["game_id"]] < date][-3:]
        if len(prior) >= 2 and row["targets"]:
            recent_team_games = sorted(
                (item for item in weekly_teams if item["team"] == team
                 and item["season_type"] == "REG" and dates[item["game_id"]] < date),
                key=lambda item: dates[item["game_id"]],
            )[-3:]
            if len(recent_team_games) == 3:
                dropbacks = mean(
                    int(item["attempts"]) + int(item["sacks_suffered"]) for item in recent_team_games
                )
                pooled_targets = sum(int(item["targets"]) for item in prior)
                pooled_dropbacks = sum(int(item["dropbacks"]) for item in prior)
                pooled_routes = sum(int(item["routes"]) for item in prior)
                latest = prior[-1]
                pooled_participation = pooled_routes / pooled_dropbacks
                latest_participation = int(latest["routes"]) / int(latest["dropbacks"])
                participation = (pooled_participation + latest_participation) / 2
                forecasts = {
                    "pooled targets per dropback": dropbacks * pooled_targets / pooled_dropbacks,
                    "recent route participation": dropbacks * participation * pooled_targets / pooled_routes,
                }
                for label, forecast in forecasts.items():
                    errors[label].append(forecast - int(row["targets"]))
                coverage[game] += 1
        if (row["routes"] and row["targets"] and row["dropbacks"]
                and 0 <= int(row["targets"]) <= int(row["routes"]) <= int(row["dropbacks"])
                and int(row["routes"]) > 0):
            history[key].append(row)
    return errors, coverage


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observations", type=Path,
                        default=Path("data/backtests/nfl-receiver-route-observations.csv"))
    parser.add_argument("--cache", type=Path, default=Path("data/cache"))
    args = parser.parse_args()
    observations = read_rows(args.observations)
    errors, coverage = replay(observations, read_rows(args.cache / "games.csv"),
                              read_rows(args.cache / "teams_2026.csv"))
    print(f"{sum(coverage.values())}/{len(observations)} rows scored across {len(coverage)} games")
    for game, count in sorted(coverage.items()):
        print(game, count)
    for label, residuals in errors.items():
        print(f"{label}: target MAE {mean(map(abs, residuals)):.2f}, bias {mean(residuals):+.2f}")
