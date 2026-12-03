"""Compare pregame score-path volume forecasts on held-out NFL weeks."""

import argparse
import csv
import gzip
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from dfs_optimizer.backtesting.play_calling import fit_play_calling, fit_team_play_calling


def load_games(schedule_path, play_path, season, through_week, *, carries=None, targets=None):
    with schedule_path.open(newline="") as handle:
        schedule = {
            row["game_id"]: row for row in csv.DictReader(handle)
            if int(row["season"]) == season and row["game_type"] == "REG"
            and int(row["week"]) <= through_week and row["total_line"] and row["spread_line"]
        }
    games = defaultdict(list)
    stream = gzip.open if play_path.suffix == ".gz" else open
    with stream(play_path, "rt", newline="") as handle:
        for row in csv.DictReader(handle):
            game = schedule.get(row["game_id"])
            if (game is None or row["qtr"] not in {"1", "2", "3", "4"}
                    or not row["score_differential"] or row["qb_kneel"] == "1"
                    or row["qb_spike"] == "1" or row["play_type"] not in {"run", "pass"}
                    or row["posteam"] not in {game["away_team"], game["home_team"]}):
                continue
            dropback = row["qb_dropback"] == "1"
            if carries is not None and not dropback and row["rush_attempt"] == "1":
                carries[row["game_id"]].append((
                    row["posteam"], carry_state(int(row["qtr"]), int(float(row["score_differential"]))),
                    row["rusher_player_id"],
                ))
            if targets is not None and dropback:
                targets[row["game_id"]].append((
                    row["posteam"], carry_state(int(row["qtr"]), int(float(row["score_differential"]))),
                    row["receiver_player_id"],
                ))
            if dropback or row["rush_attempt"] == "1":
                games[row["game_id"]].append((
                    row["posteam"] == game["home_team"], int(row["qtr"]),
                    int(float(row["score_differential"])), not dropback,
                ))
    return schedule, games


def carry_state(quarter, margin):
    if quarter >= 3:
        return (margin >= 9) - (margin <= -9)
    return 0


def matching_games(schedule, game_id, earlier, neighbors):
    game = schedule[game_id]
    total, spread = float(game["total_line"]), float(game["spread_line"])

    def distance(candidate):
        row = schedule[candidate]
        return ((float(row["total_line"]) - total) / 5) ** 2 + (
            (float(row["spread_line"]) - spread) / 4
        ) ** 2

    return sorted(earlier, key=distance)[:neighbors]


def replay(schedule, games, first_test_week, neighbors):
    # Keep each historical game's paired team paths intact.
    paths = {
        game_id: Counter((home, quarter, margin) for home, quarter, margin, _ in plays)
        for game_id, plays in games.items()
    }
    errors = defaultdict(list)
    observed_path_errors = defaultdict(list)
    scored = 0
    for week in sorted({int(schedule[game]["week"]) for game in games}):
        if week < first_test_week:
            continue
        earlier = [game for game in games if int(schedule[game]["week"]) < week]
        if not earlier:
            continue
        model = fit_play_calling(
            (quarter, margin, run)
            for game in earlier for _, quarter, margin, run in games[game]
        )
        team_plays = defaultdict(list)
        for game_id in earlier:
            game = schedule[game_id]
            for home, quarter, margin, run in games[game_id]:
                team_plays[game["home_team" if home else "away_team"]].append((quarter, margin, run))
        team_models = {
            team: fit_team_play_calling(plays, model) for team, plays in team_plays.items()
        }
        for game_id, plays in games.items():
            game = schedule[game_id]
            if int(game["week"]) != week:
                continue
            analogs = matching_games(schedule, game_id, earlier, neighbors)
            for side in (False, True):
                actual = Counter(run for home, _, _, run in plays if home == side)
                team = game["home_team" if side else "away_team"]
                team_model = team_models.get(team, model)
                for label, rate in (
                    ("quarter only", lambda q, m: model.quarter_run_rates[q]),
                    ("league score and quarter", model.run_rate),
                    ("team score and quarter", team_model.run_rate),
                ):
                    # Diagnostic only. The observed score path is unavailable at kickoff.
                    conditional_runs = sum(
                        n * rate(q, m) for (home, q, m), n in paths[game_id].items() if home == side
                    )
                    observed_path_errors[label].append(abs(conditional_runs - actual[True]))
                    expected_runs = []
                    expected_plays = []
                    for analog in analogs:
                        side_path = [(q, m, n) for (home, q, m), n in paths[analog].items()
                                     if home == side]
                        expected_plays.append(sum(n for _, _, n in side_path))
                        expected_runs.append(sum(
                            n * rate(q, m)
                            for q, m, n in side_path
                        ))
                    runs = mean(expected_runs)
                    errors[label].append((abs(mean(expected_plays) - runs - actual[False]),
                                          abs(runs - actual[True])))
            scored += 1
    print(f"{scored} games")
    for label, values in errors.items():
        print(label, "dropback MAE, called-run MAE", *(round(mean(col), 3) for col in zip(*values)))
        print("  called-run MAE given observed score path:", round(mean(observed_path_errors[label]), 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plays", type=Path)
    parser.add_argument("--schedule", type=Path, default=Path("data/cache/games.csv"))
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--first-test-week", type=int, default=9)
    parser.add_argument("--through-week", type=int, default=11)
    parser.add_argument("--neighbors", type=int, default=20)
    args = parser.parse_args()
    if args.neighbors < 1:
        parser.error("--neighbors must be positive")
    replay(*load_games(args.schedule, args.plays, args.season, args.through_week),
           args.first_test_week, args.neighbors)
