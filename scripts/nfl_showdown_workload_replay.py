"""Replay NFL workload draws against a trailing three-team-game baseline."""

import argparse
import csv
import io
import json
import zipfile
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from random import Random
from statistics import mean, median

from nfl_score_path_replay import carry_state, load_games, matching_games
from retrospective_showdown import _record, restore_run

from dfs_optimizer.services.showdown_simulation import player_workloads, team_inputs
from dfs_optimizer.backtesting.play_calling import PlayCallingModel, ScoreState, fit_play_calling
from dfs_optimizer.projections.historical import _normalize
from dfs_optimizer.backtesting.receiver_simulation import ReceivingRole
from dfs_optimizer.backtesting.showdown_workload import (
    GameScript,
    TeamVolume,
    TeamWorkload,
    simulate_showdown_workload,
)


def read_rows(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def archive_context(paths, games, season):
    selected = {}
    for path in paths:
        try:
            with zipfile.ZipFile(path) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                settings = manifest["settings"]
                if (manifest.get("sport", "nfl") != "nfl"
                        or manifest["contest_format"] != "single_game"
                        or settings.get("nfl_target_season") != season):
                    continue
                historical = next(
                    name for name in archive.namelist() if name.endswith("historical-inputs.zip")
                )
                with zipfile.ZipFile(io.BytesIO(archive.read(historical))) as inputs:
                    with inputs.open(f"snap_counts_{season}.csv") as raw:
                        snaps = list(csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")))
            record = _record(path, manifest)
            slate, _, _, _, settings = restore_run(record)
        except (KeyError, StopIteration, OSError, ValueError, zipfile.BadZipFile) as exc:
            print(f"Skipped {path.name}: {exc}")
            continue
        week = settings["nfl_target_week"]
        for game in games:
            if (int(game["season"]) != season or int(game["week"]) != week
                    or slate.teams != {game["away_team"], game["home_team"]}
                    or not game["gametime"]):
                continue
            kickoff = datetime.fromisoformat(f"{game['gameday']}T{game['gametime']}").replace(
                tzinfo=ZoneInfo("America/New_York")
            )
            previous = selected.get(game["game_id"])
            if record.created_at >= kickoff or (previous and previous[0] >= record.created_at):
                continue
            status = {_normalize(row["player"]): row for row in settings.get("player_context", [])}
            unavailable = set()
            for player in slate.players:
                name = _normalize(player.name)
                context = status.get(name, {})
                label = (context.get("injury_status") or player.status or "").strip().upper()
                if context.get("active") is False or label in {"OUT", "INACTIVE", "IR", "INJURED RESERVE"}:
                    unavailable.add((player.team, name))
            shares = {
                (row["game_id"], row["team"], _normalize(row["player"])): float(row["offense_pct"])
                for row in snaps if int(row["week"]) < week and row["offense_pct"]
                and float(row["offense_pct"]) > 0
            }
            rb_role_adjustments = {
                (row["team"], _normalize(row["player"])): (float(row["factor"]), row["reason"])
                for row in settings.get("role_adjustments", [])
                if row.get("team") and row.get("player") and row.get("factor")
                and "next healthy RB behind a higher-usage unavailable player" in row.get("reason", "")
            }
            selected[game["game_id"]] = record.created_at, unavailable, shares, rb_role_adjustments
    return selected


def snap_adjusted(model, history, team, names, shares):
    def factor(player):
        name = names[player]
        values = [shares.get((row["game_id"], team, name)) for row in history]
        if None in values:
            return 1.0
        return max(0.65, min(1.35, values[-1] / mean(values)))

    return TeamWorkload(
        {player: ReceivingRole(role.route_share, min(1.0, role.targets_per_route * factor(player)))
         for player, role in model.receiving_roles.items()},
        {player: weight * factor(player) for player, weight in model.carry_weights.items()},
        model.other_target_weight,
        model.other_carry_weight,
    )


def score_path_volumes(schedule, games, first_week, carries, targets):
    paths = {
        game_id: Counter((home, quarter, margin) for home, quarter, margin, _ in plays)
        for game_id, plays in games.items()
    }
    volumes = {}
    rotations = {}
    for week in sorted({int(schedule[game]["week"]) for game in games}):
        if week < first_week:
            continue
        earlier = [game for game in games if int(schedule[game]["week"]) < week]
        if not earlier:
            continue
        counts = defaultdict(Counter)
        target_counts = defaultdict(Counter)
        for game_id in earlier:
            if int(schedule[game_id]["week"]) >= week - 5:
                for team, state, player in carries[game_id]:
                    counts[team, state][player] += 1
                for team, state, player in targets[game_id]:
                    target_counts[team, state][player] += 1
        fitted = fit_play_calling(
            (quarter, margin, run)
            for game in earlier for _, quarter, margin, run in games[game]
        )
        quarter_only = PlayCallingModel(fitted.overall_run_rate, fitted.quarter_run_rates, {})
        for game_id in games:
            if int(schedule[game_id]["week"]) != week:
                continue
            analogs = matching_games(schedule, game_id, earlier, 20)
            paired_paths = [
                tuple([ScoreState(q, m, n) for (home, q, m), n in paths[analog].items()
                       if home == side] for side in (False, True))
                for analog in analogs
            ]
            volumes[game_id] = {}
            for label, model in (("quarter-only paths", quarter_only), ("score-aware paths", fitted)):
                random = Random(week)
                volumes[game_id][label] = [
                    (model.draw_volume(away, random), model.draw_volume(home, random))
                    for away, home in paired_paths for _ in range(10)
                ]
            rotations[game_id] = (counts, target_counts, [
                tuple(workload_mix(path, fitted) for path in pair) for pair in paired_paths
            ])
    return volumes, rotations


def workload_mix(path, model):
    runs, dropbacks = Counter(), Counter()
    for state in path:
        key = carry_state(state.quarter, state.score_margin)
        rate = model.run_rate(state.quarter, state.score_margin)
        runs[key] += state.plays * rate
        dropbacks[key] += state.plays * (1 - rate)
    return runs, dropbacks


def score_adjusted_carries(model, team, mix, counts):
    if not sum(mix.values()):
        return model
    prior = {**model.carry_weights, None: model.other_carry_weight}
    total_weight = sum(prior.values())
    weights = dict.fromkeys(prior, 0.0)
    for state, expected in mix.items():
        observed = counts.get((team, state), Counter())
        total = sum(observed.values())
        residual = total - sum(observed[player] for player in model.carry_weights)
        for player, weight in prior.items():
            actual = residual if player is None else observed[player]
            weights[player] += expected * (actual + 40 * weight / total_weight) / (total + 40)
    residual = weights.pop(None)
    return replace(model, carry_weights=weights, other_carry_weight=residual)


def score_adjusted_rb_targets(model, team, mix, counts, positions):
    volume = sum(mix.values())
    if not volume:
        return model
    roles = dict(model.receiving_roles)
    total_weight = sum(role.targets_per_route for role in roles.values()) + model.other_target_weight
    for player, role in model.receiving_roles.items():
        if positions[player] not in {"RB", "FB"}:
            continue
        prior = role.targets_per_route / total_weight
        forecast = 0.0
        for state, expected in mix.items():
            observed = counts.get((team, state), Counter())
            forecast += expected * (observed[player] + 80 * prior) / (sum(observed.values()) + 80)
        roles[player] = replace(role, targets_per_route=min(1.0, forecast / volume * total_weight))
    return replace(model, receiving_roles=roles)


def replay(cache, season, through_week, draws, archives=(), path_samples=None, rotations=None):
    players = defaultdict(list)
    names = {}
    positions = {}
    for row in read_rows(cache / f"players_{season}.csv"):
        positions[row["player_id"]] = row["position"]
        names[row["player_id"]] = _normalize(row["player_display_name"])
        players[row["game_id"], row["team"]].append(row)
    players = defaultdict(dict, {key: player_workloads(rows) for key, rows in players.items()})
    team_rows = {(row["game_id"], row["team"]): row
                 for row in read_rows(cache / f"teams_{season}.csv")}
    history = defaultdict(list)
    metrics = defaultdict(list)
    count = 0
    games = sorted(read_rows(cache / "games.csv"), key=lambda row: (row["week"].zfill(2), row["game_id"]))
    contexts = archive_context(archives, games, season) if archives else {}
    inactive_count = 0
    for game in games:
        week = int(game["week"])
        if (int(game["season"]) != season or game["game_type"] != "REG"
                or week > through_week or not game["home_score"] or not game["away_score"]):
            continue
        teams = game["away_team"], game["home_team"]
        if any((game["game_id"], team) not in team_rows for team in teams):
            continue
        prior = [[row for row in history[team] if int(row["week"]) < week][-3:]
                 for team in teams]
        for team in teams:
            history[team].append(team_rows[game["game_id"], team])
        if (archives and game["game_id"] not in contexts) or any(len(rows) < 3 for rows in prior):
            continue
        if path_samples is not None and game["game_id"] not in path_samples:
            continue
        away, home = [team_inputs(rows, players) for rows in prior]
        actual = [players[game["game_id"], team] for team in teams]
        if not all(actual):
            continue
        # Pair the three team samples by pace rank to represent a shared pace assumption.
        paired = list(zip(*(sorted(side[0], key=lambda v: v.dropbacks + v.rush_attempts)
                            for side in (away, home)), strict=True))
        variants = [("historical", away[1], home[1], frozenset(), frozenset())]
        if archives:
            _, unavailable, shares, _ = contexts[game["game_id"]]
            inactive = [
                frozenset(player for player in inputs[2] if (team, names[player]) in unavailable)
                for team, inputs in zip(teams, (away, home), strict=True)
            ]
            inactive_count += sum(map(len, inactive))
            variants.append(("availability", away[1], home[1], *inactive))
            variants.append((
                "availability+snaps",
                snap_adjusted(away[1], prior[0], teams[0], names, shares),
                snap_adjusted(home[1], prior[1], teams[1], names, shares),
                *inactive,
            ))
        volume_options = {"recent volume": paired}
        if path_samples is not None:
            volume_options.update(path_samples[game["game_id"]])
        for (label, away_model, home_model, inactive_away, inactive_home), (volume_label, samples) in (
            (variant, option) for variant in variants for option in volume_options.items()
        ):
            options = {volume_label: [GameScript(volume_label, 1, samples, away_model, home_model)]}
            if rotations is not None and volume_label == "score-aware paths":
                counts, target_counts, mixes = rotations[game["game_id"]]
                options[volume_label] = [
                    GameScript(volume_label, 1, samples[start:start + 10], away_model, home_model)
                    for start in range(0, len(samples), 10)
                ]
                options["score-aware carry shares"] = [
                    GameScript(
                        volume_label, 1, samples[index * 10:(index + 1) * 10],
                        score_adjusted_carries(away_model, teams[0], away_mix[0], counts),
                        score_adjusted_carries(home_model, teams[1], home_mix[0], counts),
                    )
                    for index, (away_mix, home_mix) in enumerate(mixes)
                ]
                options["score-aware RB carries and targets"] = [
                    replace(
                        script,
                        away=score_adjusted_rb_targets(
                            script.away, teams[0], away_mix[1], target_counts, positions
                        ),
                        home=score_adjusted_rb_targets(
                            script.home, teams[1], home_mix[1], target_counts, positions
                        ),
                    )
                    for script, (away_mix, home_mix) in zip(
                        options["score-aware carry shares"], mixes, strict=True
                    )
                ]
            for option, scripts in options.items():
                outcomes = simulate_showdown_workload(
                    scripts, inactive_away=inactive_away, inactive_home=inactive_home,
                    draws=draws, seed=count,
                )
                for side, inputs, observed in zip(("away", "home"), (away, home), actual, strict=True):
                    team_outcomes = [getattr(outcome, side) for outcome in outcomes]
                    for player, prior_total in inputs[2].items():
                        if not any(prior_total):
                            continue
                        if player not in observed:
                            if label == "historical" and volume_label == "recent volume":
                                metrics["missing"].append(1)
                            continue
                        for col, metric, cutoff in ((0, "targets", 8), (1, "carries", 15)):
                            if not prior_total[col] or (path_samples is not None and col == 1
                                                        and positions[player] not in {"RB", "FB"}):
                                continue
                            samples = sorted(
                                (item.receiving.targets if col == 0 else item.carries)[player]
                                for item in team_outcomes
                            )
                            outcome = observed[player][col]
                            probability = mean(value >= cutoff for value in samples)
                            low, high = samples[draws // 10], samples[draws * 9 // 10]
                            result = (
                                abs(prior_total[col] / 3 - outcome), abs(median(samples) - outcome),
                                low <= outcome <= high, high - low, probability, outcome >= cutoff,
                            )
                            metrics[label, option, metric].append(result)
                            if col == 0 and positions[player] in {"RB", "FB"} and rotations is not None:
                                metrics[label, option, "RB/FB targets (4+ tail)"].append((
                                    *result[:4], mean(value >= 4 for value in samples), outcome >= 4,
                                ))
        count += 1
    print(f"{count} games, {len(metrics['missing'])} forecast player-games without a result row")
    print("metric n baseline_MAE simulated_median_MAE interval_coverage interval_width tail_predicted tail_actual")
    if archives:
        print(f"{inactive_count} archived unavailable players matched historical usage")
    for key, values in metrics.items():
        if key != "missing":
            print(*key, len(values), *(round(mean(col), 3) for col in zip(*values)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("data/cache"))
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--through-week", type=int, default=11)
    parser.add_argument("--draws", type=int, default=1000)
    parser.add_argument("--archive", type=Path, nargs="+", default=[])
    parser.add_argument("--score-path-plays", type=Path)
    parser.add_argument("--first-test-week", type=int, default=9)
    args = parser.parse_args()
    paths = rotations = None
    if args.score_path_plays:
        carries = defaultdict(list)
        targets = defaultdict(list)
        schedule, games = load_games(
            args.cache / "games.csv", args.score_path_plays, args.season, args.through_week, carries=carries, targets=targets
        )
        paths, rotations = score_path_volumes(schedule, games, args.first_test_week, carries, targets)
    replay(args.cache, args.season, args.through_week, args.draws, args.archive, paths, rotations)
