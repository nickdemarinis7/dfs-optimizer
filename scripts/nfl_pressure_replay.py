"""Replay or forecast PFF pressure rates from dated quarterback passing reports.

Input CSV columns: game_date,offense,defense,dropbacks,pressured_dropbacks.
Use one row per offense per game, summing quarterback rows when needed.
Optional game_context marks historical conditions such as severe_weather.
"""

import argparse
import csv
from collections import defaultdict
from datetime import date
from statistics import mean


def predictions(rows, offense, defense, kickoff_date, *, severe_weather_weight=1.0):
    earlier = [row for row in rows if row[0] < kickoff_date]
    if not earlier:
        raise ValueError("No pressure observations before the forecast date")
    def weight(row):
        return severe_weather_weight if row[5] == "severe_weather" else 1.0

    league_rate = sum(row[4] * weight(row) for row in earlier) / sum(
        row[3] * weight(row) for row in earlier
    )

    def estimate(index, team):
        matched = [row for row in earlier if row[index] == team]
        dropbacks = sum(row[3] * weight(row) for row in matched)
        pressures = sum(row[4] * weight(row) for row in matched)
        return (pressures + 100 * league_rate) / (dropbacks + 100)

    offense_rate = estimate(1, offense)
    defense_rate = estimate(2, defense)
    return {
        "sample average": league_rate,
        "offense only": offense_rate,
        "offense and defense": min(1.0, max(0.0, offense_rate + defense_rate - league_rate)),
    }


def load_observations(path):
    observations = {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            key = (date.fromisoformat(row["game_date"]), row["offense"].strip().upper(),
                   row["defense"].strip().upper())
            drops, pressures = int(row["dropbacks"]), int(row["pressured_dropbacks"])
            if not all(key[1:]) or key[1] == key[2] or drops <= 0 or not 0 <= pressures <= drops:
                raise ValueError(f"Invalid pressure observation for {key}")
            if key in observations:
                raise ValueError(f"Duplicate pressure observation for {key}")
            observations[key] = drops, pressures, (row.get("game_context") or "").strip()
    return [(*key, *counts) for key, counts in sorted(observations.items())]


def replay(rows, first_test_date, *, severe_weather_weight=1.0, min_prior_defense_games=0):
    errors = defaultdict(list)
    for game_date, offense, defense, drops, pressures, _ in rows:
        if game_date < first_test_date or game_date == rows[0][0]:
            continue
        if min_prior_defense_games:
            earlier = [row for row in rows if row[0] < game_date]
            if (sum(row[2] == defense for row in earlier) < min_prior_defense_games
                    or not any(row[1] == offense for row in earlier)):
                continue
        rates = predictions(rows, offense, defense, game_date,
                            severe_weather_weight=severe_weather_weight)
        for label, rate in rates.items():
            errors[label].append(abs(rate * drops - pressures))
    if not errors:
        raise ValueError("No held-out games have earlier pressure observations")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--first-test-date", type=date.fromisoformat)
    mode.add_argument("--forecast", nargs=3, metavar=("DATE", "OFFENSE", "DEFENSE"))
    parser.add_argument("--severe-weather-weight", type=float, default=1.0,
                        help="Relative weight of severe-weather history for this comparison")
    parser.add_argument("--min-prior-defense-games", type=int, default=0,
                        help="Replay only games with this much prior defense coverage and prior offense data")
    args = parser.parse_args()
    if args.min_prior_defense_games < 0 or (args.forecast and args.min_prior_defense_games):
        parser.error("--min-prior-defense-games must be nonnegative and is for replay only")
    if not 0 < args.severe_weather_weight <= 1:
        parser.error("--severe-weather-weight must be above zero and at most one")
    rows = load_observations(args.observations)
    if args.forecast:
        game_date, offense, defense = args.forecast
        cutoff = date.fromisoformat(game_date)
        offense, defense = offense.upper(), defense.upper()
        rates = predictions(rows, offense, defense, cutoff,
                            severe_weather_weight=args.severe_weather_weight)
        earlier = [row for row in rows if row[0] < cutoff]
        print(f"Prior reports: {sum(row[1] == offense for row in earlier)} for {offense} offense, "
              f"{sum(row[2] == defense for row in earlier)} for {defense} defense")
        for label, rate in rates.items():
            print(f"{label}: {rate:.1%}")
    else:
        for label, values in replay(
            rows, args.first_test_date, severe_weather_weight=args.severe_weather_weight,
            min_prior_defense_games=args.min_prior_defense_games,
        ).items():
            print(f"{label}: {len(values)} team-games, pressured-dropback MAE {mean(values):.3f}")
