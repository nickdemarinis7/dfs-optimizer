"""Compare goal-line carry shares on held-out NFL weeks."""

import argparse
import csv
import gzip
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean


def load_carries(path):
    weeks = defaultdict(list)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row["season_type"] != "REG" or row["play_type"] != "run"
                    or row["qtr"] not in {"1", "2", "3", "4"} or row["qb_dropback"] == "1"
                    or row["qb_kneel"] == "1" or row["rush_attempt"] != "1"
                    or not row["posteam"] or not row["yardline_100"]):
                continue
            weeks[int(row["week"])].append((
                row["game_id"], row["posteam"], row["rusher_player_id"] or None,
                0 < float(row["yardline_100"]) <= 5,
            ))
    return weeks


def replay(weeks, first_week, last_week):
    scores = defaultdict(list)
    games = set()
    team_games = 0
    for week in range(first_week, last_week + 1):
        carries, goal_line = defaultdict(Counter), defaultdict(Counter)
        for prior_week in range(max(1, week - 5), week):
            for _, team, player, inside_five in weeks.get(prior_week, ()):
                carries[team][player] += 1
                if inside_five:
                    goal_line[team][player] += 1
        outcomes = defaultdict(Counter)
        for game, team, player, inside_five in weeks.get(week, ()):
            if inside_five and carries[team]:
                outcomes[game, team][player if player in carries[team] else None] += 1
        for (game, team), actual in outcomes.items():
            games.add(game)
            team_games += 1
            players = carries[team].keys() | {None}
            total = sum(carries[team].values()) + 1
            baseline = {
                player: (carries[team][player] + (player is None)) / total for player in players
            }
            attempts = sum(actual.values())
            for prior_attempts in (None, 5, 10, 20):
                if prior_attempts is None:
                    rates = baseline
                else:
                    denominator = sum(goal_line[team].values()) + prior_attempts
                    rates = {player: (goal_line[team][player] + prior_attempts * rate) / denominator
                             for player, rate in baseline.items()}
                # Multiclass Brier score per carry and allocation error per team-game.
                squared_rates = sum(rate ** 2 for rate in rates.values())
                for player, count in actual.items():
                    scores[prior_attempts, "brier"].extend(
                        [1 - 2 * rates[player] + squared_rates] * count
                    )
                scores[prior_attempts, "carry error"].append(
                    sum(abs(attempts * rate - actual[player]) for player, rate in rates.items()) / 2
                )
    print(f"{len(games)} games, {team_games} team-games, {len(scores[None, 'brier'])} goal-line carries")
    print("method, Brier per carry, allocation error per team-game")
    for prior_attempts in (None, 5, 10, 20):
        if scores[prior_attempts, "brier"]:
            print(f"goal-line share + {prior_attempts} prior carries"
                  if prior_attempts is not None else "overall carry share",
                  round(mean(scores[prior_attempts, "brier"]), 4),
                  round(mean(scores[prior_attempts, "carry error"]), 4))


def volume_replay(weeks, schedule_path, first_week, last_week, preview_game=None):
    with schedule_path.open(newline="") as handle:
        schedule = {
            row["game_id"]: row for row in csv.DictReader(handle)
            if row["game_type"] == "REG" and row["total_line"] and row["spread_line"]
        }
    by_week = defaultdict(Counter)
    for week, plays in weeks.items():
        for game, team, _, inside_five in plays:
            if game in schedule:
                by_week[week][game, team] += inside_five

    def implied_points(game_id, team):
        row = schedule[game_id]
        spread = float(row["spread_line"])
        return (float(row["total_line"]) + (spread if team == row["home_team"] else -spread)) / 2

    scores = defaultdict(list)
    team_games = 0
    for week in range(first_week, last_week + 1):
        earlier = [((game, team), count) for prior in range(max(1, week - 5), week)
                   for (game, team), count in by_week[prior].items()]
        if not earlier:
            continue
        league = mean(count for _, count in earlier)
        upcoming = list(by_week.get(week, {}).items())
        if preview_game and int(schedule[preview_game]["week"]) == week:
            game = schedule[preview_game]
            upcoming = [row for row in upcoming if row[0][0] != preview_game]
            upcoming.extend(((preview_game, team), None) for team in (
                game["away_team"], game["home_team"]
            ))
        for (game, team), actual in upcoming:
            points = implied_points(game, team)
            team_history = [count for (_, past_team), count in earlier if past_team == team]
            analogs = sorted(earlier, key=lambda item: abs(implied_points(*item[0]) - points))[:30]
            market = mean(count for _, count in analogs)
            estimates = {
                "league": league,
                "recent team": (sum(team_history) + 3 * league) / (len(team_history) + 3),
                "market": market,
                "market + recent team": (sum(team_history) + 3 * market) / (len(team_history) + 3),
            }
            if actual is None:
                print(game, team, f"implied points={points:.1f}",
                      {label: round(value, 2) for label, value in estimates.items()})
                continue
            team_games += 1
            for label, prediction in estimates.items():
                scores[label, "MAE"].append(abs(prediction - actual))
                scores[label, "MSE"].append((prediction - actual) ** 2)
    print(f"{team_games} team-games including zero-attempt games")
    for label in ("league", "recent team", "market", "market + recent team"):
        if scores[label, "MAE"]:
            print(label, *(round(mean(scores[label, metric]), 3) for metric in ("MAE", "MSE")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plays", type=Path)
    parser.add_argument("--first-week", type=int, default=9)
    parser.add_argument("--last-week", type=int, default=11)
    parser.add_argument("--schedule", type=Path)
    parser.add_argument("--preview-game")
    args = parser.parse_args()
    weeks = load_carries(args.plays)
    if args.schedule:
        volume_replay(weeks, args.schedule, args.first_week, args.last_week, args.preview_game)
    else:
        replay(weeks, args.first_week, args.last_week)
