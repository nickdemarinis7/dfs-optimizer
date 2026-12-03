"""Test offensive sack allowance and defensive sack rates on held-out NFL weeks."""

import argparse
import csv
import gzip
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean


def replay(path, season, first_test_week, prior_dropbacks=150):
    games = defaultdict(Counter)
    with gzip.open(path, "rt", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row["season"] != str(season) or row["season_type"] != "REG"
                    or row["qtr"] not in {"1", "2", "3", "4"}
                    or row["play_type"] not in {"run", "pass"} or row["qb_dropback"] != "1"
                    or row["qb_spike"] == "1" or row["qb_kneel"] == "1"
                    or not row["posteam"] or not row["defteam"] or row["sack"] not in {"0", "1"}):
                continue
            key = (int(row["week"]), row["game_id"], row["posteam"], row["defteam"])
            games[key][int(row["sack"])] += 1

    weeks = defaultdict(list)
    for (week, game, offense, defense), counts in games.items():
        weeks[week].append((offense, defense, counts))
    league = Counter()
    offenses, defenses = defaultdict(Counter), defaultdict(Counter)
    errors = defaultdict(list)
    for week, matchups in sorted(weeks.items()):
        if week >= first_test_week and league.total():
            league_rate = league[1] / league.total()
            for offense, defense, counts in matchups:
                off, opp = offenses[offense], defenses[defense]
                off_rate = (off[1] + prior_dropbacks * league_rate) / (off.total() + prior_dropbacks)
                def_rate = (opp[1] + prior_dropbacks * league_rate) / (opp.total() + prior_dropbacks)
                # Score the sack rate conditional on actual dropbacks to isolate the matchup effect.
                for label, rate in (
                    ("league", league_rate),
                    ("offense", off_rate),
                    ("offense + defense", max(0.0, min(1.0, off_rate + def_rate - league_rate))),
                ):
                    errors[label].append((
                        abs(rate * counts.total() - counts[1]),
                        counts[0] * rate**2 + counts[1] * (1 - rate)**2,
                        counts.total(),
                    ))
        for offense, defense, counts in matchups:
            league.update(counts)
            offenses[offense].update(counts)
            defenses[defense].update(counts)
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plays", type=Path)
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--first-test-week", type=int, default=5)
    args = parser.parse_args()
    errors = replay(args.plays, args.season, args.first_test_week)
    for label, rows in errors.items():
        print(f"{label}: {len(rows)} team-games, sack MAE {mean(r[0] for r in rows):.3f}, "
              f"Brier {sum(r[1] for r in rows) / sum(r[2] for r in rows):.5f}")
