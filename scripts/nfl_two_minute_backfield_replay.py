"""Test whether earlier two-minute usage predicts individual RB targets."""

import argparse
import csv
import gzip
from math import sqrt
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean, median


def load_personnel(path):
    import pandas as pd

    columns = ["nflverse_game_id", "play_id", "offense_players"]
    rows = pd.read_parquet(path, columns=columns).dropna()
    return {
        (game, int(play)): frozenset(players.split(";"))
        for game, play, players in rows.itertuples(index=False, name=None)
        if players
    }


def load_plays(path, season, personnel=None):
    weeks = defaultdict(list)
    stream = gzip.open if path.suffix == ".gz" else open
    with stream(path, "rt", newline="") as handle:
        for row in csv.DictReader(handle):
            if (int(row["season"]) != season or row["season_type"] != "REG"
                    or row["qtr"] not in {"1", "2", "3", "4"}
                    or row["qb_dropback"] != "1" or row["qb_spike"] == "1"
                    or row["play_type"] not in {"pass", "run"}
                    or not row["posteam"] or not row["half_seconds_remaining"]
                    or not row["score_differential"]):
                continue
            hurry_up = (
                float(row["half_seconds_remaining"]) <= 120
                and float(row["score_differential"]) <= 0
            )
            long_yardage = (
                row["down"] in {"3", "4", "3.0", "4.0"}
                and float(row["ydstogo"] or 0) >= 5
            )
            second_half = row["qtr"] in {"3", "4"}
            trailing = float(row["score_differential"]) < 0
            on_field = None
            if personnel is not None:
                on_field = personnel.get((row["game_id"], int(float(row["play_id"]))))
                if not on_field:
                    continue
            weeks[int(row["week"])].append((
                row["game_id"], row["posteam"], row["receiver_player_id"], hurry_up, long_yardage, on_field, second_half, trailing
            ))
    return weeks


def score_full_game(volume_draws, rates, actual, *, ordinary_rate=None):
    samples = [[] for _ in rates]
    if ordinary_rate is None:
        ordinary_rate = rates[0]
    for (ordinary, hurry), seed in volume_draws:
        random = Random(seed)
        ordinary_targets = sum(random.random() < ordinary_rate for _ in range(ordinary))
        hurry_draws = [random.random() for _ in range(hurry)]
        for values, rate in zip(samples, rates, strict=True):
            values.append(ordinary_targets + sum(draw < rate for draw in hurry_draws))
    for values in samples:
        values.sort()
        probability = mean(value >= 4 for value in values)
        yield (
            abs(median(values) - actual),
            values[len(values) // 10] <= actual <= values[(9 * len(values) - 1) // 10],
            probability, actual >= 4, (probability - (actual >= 4)) ** 2,
        )


def replay(weeks, player_rows, first_week, last_week, *, use_personnel=False, full_game=False, schedule=None, availability=None):
    positions = defaultdict(dict)
    names = {}
    display_names = {}
    for row in player_rows:
        if availability is not None:
            from dfs_optimizer.projections.historical import _normalize

            names[row["player_id"]] = _normalize(row["player_display_name"])
            display_names[row["player_id"]] = row["player_display_name"]
        if row["position"] in {"RB", "FB"}:
            positions[row["game_id"], row["team"]][row["player_id"]] = row["position"]
    results = defaultdict(list)
    scored_games = set()
    random = Random(0)
    full_game_scores = defaultdict(list)
    role_scores = defaultdict(list)
    trend_scores = defaultdict(list)
    archive_cases = []
    unscored_role_cases = set()
    for week in range(first_week, last_week + 1):
        dropbacks, hurry_dropbacks = Counter(), Counter()
        targets, hurry_targets = Counter(), Counter()
        long_dropbacks, long_targets = Counter(), Counter()
        candidates = defaultdict(set)
        recent_volumes = defaultdict(Counter)
        recent_targets = defaultdict(Counter)
        recent_snaps = defaultdict(Counter)
        defensive_dropbacks, defensive_rb_targets = Counter(), Counter()
        snaps, long_snaps, on_field_targets, long_on_field_targets = (
            Counter(), Counter(), Counter(), Counter()
        )
        for previous_week in range(week - 5, week):
            for game, team, receiver, hurry_up, long_yardage, on_field, _, _ in weeks[previous_week]:
                if schedule is not None and game in schedule:
                    opponent, _, _ = schedule[game][team]
                    defensive_dropbacks[opponent] += 1
                    defensive_rb_targets[opponent] += receiver in positions[game, team]
                recent_volumes[game, team][hurry_up] += 1
                dropbacks[team] += 1
                hurry_dropbacks[team] += hurry_up
                long_dropbacks[team] += long_yardage
                candidates[team].update(positions[game, team])
                for player in positions[game, team].keys() & (on_field or ()):
                    snaps[team, player] += 1
                    recent_snaps[game, team][player] += 1
                    long_snaps[team, player] += long_yardage
                if on_field and receiver in on_field:
                    on_field_targets[team, receiver] += 1
                    long_on_field_targets[team, receiver] += long_yardage
                if receiver:
                    targets[team, receiver] += 1
                    recent_targets[game, team][receiver] += 1
                    hurry_targets[team, receiver] += hurry_up
                    long_targets[team, receiver] += long_yardage
        actual = defaultdict(Counter)
        game_targets = defaultdict(Counter)
        late_dropbacks, trailing_dropbacks = Counter(), Counter()
        for game, team, receiver, hurry_up, _, _, second_half, trailing in weeks[week]:
            game_targets[game, team][receiver] += 1
            if second_half:
                late_dropbacks[game, team] += 1
                trailing_dropbacks[game, team] += trailing
            if hurry_up:
                actual[game, team][receiver] += 1
        scored = game_targets if full_game else actual
        team_volumes = defaultdict(list)
        for (_, team), counts in recent_volumes.items():
            team_volumes[team].append((counts[False], counts[True]))
        for game, team in scored:
            if schedule is not None and game not in schedule:
                continue
            counts = actual[game, team]
            volume_draws = [
                (random.choice(team_volumes[team]), random.getrandbits(64))
                for _ in range(500)
            ] if full_game and team_volumes[team] else []
            if schedule is not None and volume_draws:
                opponent, spread, total = schedule[game][team]
                analogs = []
                for (prior_game, prior_team), prior_counts in recent_volumes.items():
                    if prior_game not in schedule:
                        continue
                    _, prior_spread, prior_total = schedule[prior_game][prior_team]
                    distance = ((spread - prior_spread) / 4) ** 2 + ((total - prior_total) / 5) ** 2
                    analogs.append((distance, (prior_counts[False], prior_counts[True])))
                nearest = [volume for _, volume in sorted(analogs)[:20]]
                if not nearest:
                    continue
                market_draws = [(random.choice(nearest), seed) for _, seed in volume_draws]
                league_rate = sum(defensive_rb_targets.values()) / max(1, sum(defensive_dropbacks.values()))
                opponent_rate = (defensive_rb_targets[opponent] + 100 * league_rate) / (
                    defensive_dropbacks[opponent] + 100
                )
                opponent_factor = sqrt(opponent_rate / league_rate) if league_rate else 1.0
            if not hurry_dropbacks[team]:
                continue
            archived_roles = availability[game][3] if availability is not None and game in availability else {}
            if archived_roles:
                scorable_names = {
                    names[player] for player in candidates[team] & positions[game, team].keys()
                    if targets[team, player]
                }
                unscored_role_cases.update(
                    (game, name) for role_team, name in archived_roles
                    if role_team == team and name not in scorable_names
                )
            for player in sorted(candidates[team] & positions[game, team].keys()):
                if not targets[team, player]:
                    continue
                opportunities = sum(counts.values())
                outcomes = counts[player]
                baseline = targets[team, player] / dropbacks[team]
                # Shrink the specialized rate toward the player's overall rate.
                adjusted = (hurry_targets[team, player] + 40 * baseline) / (hurry_dropbacks[team] + 40)
                long_rate = (long_targets[team, player] + 40 * baseline) / (
                    long_dropbacks[team] + 40
                )
                result = (opportunities, outcomes, baseline, adjusted, long_rate)
                if use_personnel:
                    key = team, player
                    overall_snap_share = snaps[key] / dropbacks[team]
                    long_snap_share = (long_snaps[key] + 20 * overall_snap_share) / (
                        long_dropbacks[team] + 20
                    )
                    overall_conversion = on_field_targets[key] / max(1, snaps[key])
                    conversion = (long_on_field_targets[key] + 20 * overall_conversion) / (
                        long_snaps[key] + 20
                    )
                    result += (long_snap_share * conversion,)
                if full_game:
                    actual_targets = game_targets[game, team][player]
                    for index, score in enumerate(score_full_game(volume_draws, result[2:], actual_targets)):
                        full_game_scores[index].append(score)
                        if index == 0:
                            score_baseline = score
                    if availability is not None:
                        team_games = [key for key in recent_volumes if key[1] == team]
                        latest = team_games[-1]
                        latest_rate = recent_targets[latest][player] / sum(recent_volumes[latest].values())
                        role_shift = latest_rate >= baseline + 0.035
                        trials = {"one-game increase": (role_shift, latest_rate)}
                        if len(team_games) >= 3:
                            earlier, recent = team_games[:-2], team_games[-2:]
                            earlier_volume = sum(sum(recent_volumes[key].values()) for key in earlier)
                            recent_volume = sum(sum(recent_volumes[key].values()) for key in recent)
                            earlier_rate = sum(recent_targets[key][player] for key in earlier) / earlier_volume
                            recent_rate = sum(recent_targets[key][player] for key in recent) / recent_volume
                            sustained = all(
                                recent_targets[key][player] / sum(recent_volumes[key].values())
                                >= earlier_rate + 0.035
                                for key in recent
                            )
                            trials["two-game increase"] = sustained, recent_rate
                            if use_personnel:
                                earlier_snap_share = sum(recent_snaps[key][player] for key in earlier) / earlier_volume
                                recent_snap_share = sum(recent_snaps[key][player] for key in recent) / recent_volume
                                confirmed = sustained and recent_snap_share >= earlier_snap_share + 0.10
                                trials["two-game increase with more passing snaps"] = confirmed, recent_rate
                        for name, (applied, rate) in trials.items():
                            score = score_baseline
                            if applied:
                                adjusted = (baseline + rate) / 2
                                score, = score_full_game(volume_draws, (adjusted,), actual_targets)
                            trend_scores[name].append((
                                applied, score_baseline[0], score[0], score_baseline[4], score[4]
                            ))
                        roles = ["recent target rate rose" if role_shift else "other recent target trend"]
                        if game in availability:
                            _, unavailable, _, _ = availability[game]
                            vacancy = any(
                                (team, names[back]) in unavailable
                                and targets[team, back] / dropbacks[team] >= 0.05
                                for back in candidates[team] - {player}
                            )
                            roles.append("archived RB vacancy" if vacancy else "no archived RB vacancy")
                        archived_role = archived_roles.get((team, names[player]))
                        if archived_role:
                            factor, _ = archived_role
                            trial, = score_full_game(
                                volume_draws, (min(1.0, baseline * factor),), actual_targets
                            )
                            archive_cases.append((
                                game, display_names[player], factor, actual_targets,
                                score_baseline[2], trial[2], score_baseline[0], trial[0],
                            ))
                        for role in roles:
                            role_scores[role].append((score_baseline[2], actual_targets >= 4))
                    if schedule is not None:
                        adjusted_rate = min(1.0, baseline * opponent_factor)
                        comparisons = [
                            (volume_draws, adjusted_rate), (market_draws, baseline),
                            (market_draws, adjusted_rate),
                        ]
                        for index, (volumes, rate) in enumerate(comparisons, len(result) - 2):
                            score, = score_full_game(volumes, (rate,), actual_targets)
                            full_game_scores[index].append(score)
                    scored_games.add(game)
                    continue
                results["all"].append(result)
                game_team = game, team
                if 2 * trailing_dropbacks[game_team] > late_dropbacks[game_team]:
                    results["trailing on most second-half dropbacks"].append(result)
                if use_personnel and long_dropbacks[team] and sum(
                    4 * long_snaps[team, back] >= long_dropbacks[team]
                    for back in candidates[team]
                ) >= 2:
                    results["split passing-down snaps"].append(result)
                scored_games.add(game)
    methods = ["overall rate", "two-minute rate", "long-yardage rate"]
    if use_personnel:
        methods.append("passing-down personnel")
    if schedule is not None:
        methods.extend(("opponent tendency", "market analogs", "market and opponent"))
    if full_game:
        print(f"{len(scored_games)} games, {len(full_game_scores[0])} full-game RB/FB forecasts")
        print("method MAE interval_coverage predicted_4plus actual_4plus Brier_4plus")
        for index, label in enumerate(methods):
            print(label, *(round(mean(col), 4) for col in zip(*full_game_scores[index])))
        for role, outcomes in role_scores.items():
            forecast, actual = map(mean, zip(*outcomes))
            print(f"{role}: n={len(outcomes)}, expected 4+={forecast:.3f}, observed 4+={actual:.3f}")
        for trial, scores in trend_scores.items():
            print(trial, f"n={len(scores)}, applied={sum(row[0] for row in scores)}",
                  "baseline MAE, trial MAE, baseline Brier, trial Brier",
                  *(round(mean(col), 4) for col in list(zip(*scores))[1:]))
        if availability:
            print(f"Scored {len(archive_cases)} explicit archived replacement adjustments")
            for game, player, factor, actual, baseline, trial, error, trial_error in archive_cases:
                print(game, player, f"factor={factor:.3f}, actual={actual}, "
                      f"4+ probability={baseline:.3f}->{trial:.3f}, "
                      f"absolute error={error:.1f}->{trial_error:.1f}")
            for game, name in sorted(unscored_role_cases):
                print(game, name, "missing a prior target rate or a scored result")
        return
    print(f"{len(scored_games)} games, {len(results['all'])} RB/FB forecasts")
    if not results["all"]:
        return
    print("method target_MAE per_dropback_Brier predicted_targets actual_targets")
    for name, cohort in results.items():
        print(f"{name}: {len(cohort)} forecasts")
        for index, label in enumerate(methods, 2):
            print(label, *(round(value, 4) for value in (
                mean(abs(row[0] * row[index] - row[1]) for row in cohort),
                sum(row[1] * (1 - row[index]) ** 2 + (row[0] - row[1]) * row[index] ** 2
                    for row in cohort) / sum(row[0] for row in cohort),
                sum(row[0] * row[index] for row in cohort),
                sum(row[1] for row in cohort),
            )))


def load_matchups(path, season):
    matchups = {}
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if int(row["season"]) != season or not row["spread_line"] or not row["total_line"]:
                continue
            home, away = row["home_team"], row["away_team"]
            spread, total = float(row["spread_line"]), float(row["total_line"])
            matchups[row["game_id"]] = {home: (away, spread, total), away: (home, -spread, total)}
    return matchups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plays", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("data/cache"))
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--first-week", type=int, default=9)
    parser.add_argument("--last-week", type=int, default=11)
    parser.add_argument("--participation", type=Path)
    parser.add_argument("--full-game", action="store_true")
    parser.add_argument("--matchup-context", action="store_true")
    parser.add_argument("--audit-archives", type=Path, nargs="+")
    parser.add_argument("--audit-roles", action="store_true")
    args = parser.parse_args()
    if args.audit_roles and not args.full_game:
        parser.error("--audit-roles requires --full-game")
    availability = {} if args.audit_roles else None
    if args.audit_archives:
        if not args.full_game:
            parser.error("--audit-archives requires --full-game")
        from nfl_showdown_workload_replay import archive_context, read_rows

        availability = archive_context(
            args.audit_archives, read_rows(args.cache / "games.csv"), args.season
        )
    if args.matchup_context and not args.full_game:
        parser.error("--matchup-context requires --full-game")
    schedule = load_matchups(args.cache / "games.csv", args.season) if args.matchup_context else None
    personnel = load_personnel(args.participation) if args.participation else None
    with (args.cache / f"players_{args.season}.csv").open(newline="", encoding="utf-8-sig") as handle:
        replay(
            load_plays(args.plays, args.season, personnel), csv.DictReader(handle),
            args.first_week, args.last_week, use_personnel=personnel is not None, full_game=args.full_game, schedule=schedule, availability=availability,
        )
