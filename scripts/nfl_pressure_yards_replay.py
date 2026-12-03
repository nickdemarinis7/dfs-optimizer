"""Compare matchup-adjusted passing yards with a QB's prior yards per dropback."""

import argparse
import csv
from datetime import date
from statistics import mean

from nfl_pressure_replay import load_observations, predictions


def efficiency(history, weather_weight):
    clean_drops = clean_yards = pressured_drops = pressured_yards = 0.0
    for row in history:
        weight = weather_weight if row["game_context"] == "severe_weather" else 1.0
        clean_drops += weight * int(row["clean_dropbacks"])
        clean_yards += weight * int(row["clean_passing_yards"])
        pressured_drops += weight * int(row["pressured_dropbacks"])
        pressured_yards += weight * int(row["pressured_passing_yards"])
    return (
        (clean_yards + pressured_yards) / (clean_drops + pressured_drops),
        clean_yards / clean_drops,
        pressured_yards / pressured_drops,
    )


def compare(rows, pressure_rows, weather_weight):
    errors = []
    for row in sorted(rows, key=lambda row: row["game_date"]):
        kickoff = date.fromisoformat(row["game_date"])
        earlier = [
            prior for prior in rows
            if prior["quarterback"] == row["quarterback"]
            and prior["offense"] == row["offense"]
            and prior["game_date"] < row["game_date"]
        ]
        if not earlier:
            continue
        baseline, clean, pressured = efficiency(earlier, weather_weight)
        rate = predictions(
            pressure_rows, row["offense"], row["defense"], kickoff,
            severe_weather_weight=weather_weight,
        )["offense and defense"]
        drops = int(row["clean_dropbacks"]) + int(row["pressured_dropbacks"])
        actual = int(row["clean_passing_yards"]) + int(row["pressured_passing_yards"])
        adjusted = (clean * (1 - rate) + pressured * rate) * drops
        errors.append((abs(baseline * drops - actual), abs(adjusted - actual)))
        print(f'{kickoff} {row["offense"]}: {actual} actual, '
              f'{baseline * drops:.1f} baseline, {adjusted:.1f} pressure-adjusted')
    baseline_errors, adjusted_errors = zip(*errors)
    print(f"{len(errors)} QB-games: baseline MAE {mean(baseline_errors):.1f}, "
          f"pressure-adjusted MAE {mean(adjusted_errors):.1f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("splits")
    parser.add_argument("pressure_observations")
    args = parser.parse_args()
    with open(args.splits, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    pressure_rows = load_observations(args.pressure_observations)
    compare(rows, pressure_rows, 1.0)
    print("Forecast sensitivity per 35 dropbacks, KC at LA")
    for weight in (1.0, 0.5):
        for offense, defense in (("KC", "LA"), ("LA", "KC")):
            history = [row for row in rows if row["offense"] == offense
                       and row["game_date"] < "2026-12-03"]
            baseline, clean, pressured = efficiency(history, weight)
            rate = predictions(
                pressure_rows, offense, defense, date(2026, 12, 3),
                severe_weather_weight=weight,
            )["offense and defense"]
            adjusted = clean * (1 - rate) + pressured * rate
            print(f"{offense}, weather weight {weight:.1f}: {rate:.1%} pressure, "
                  f"{(adjusted - baseline) * 35:+.1f} yards versus baseline")
