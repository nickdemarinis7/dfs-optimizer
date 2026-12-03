"""Experimental Showdown reranking from weekly NFL workload history."""

import csv
import re
from collections import defaultdict
from dataclasses import replace
from statistics import mean

from dfs_optimizer.backtesting.rb_chart import apply_backfield_roles

from dfs_optimizer.backtesting.receiver_simulation import ReceivingRole
from dfs_optimizer.backtesting.showdown_scoring import (
    PlayerEfficiency, TeamEfficiency, rank_showdown_lineups, score_showdown_draws,
)
from dfs_optimizer.backtesting.showdown_workload import (
    GameScript, TeamVolume, TeamWorkload, simulate_showdown_workload,
)
from dfs_optimizer.models import Position

from .projections import historical_data_paths
from .showdown_game_context import ShowdownGameContext, load_showdown_game_context


def _normalized(name):
    return "".join(character for character in name.casefold() if character.isalnum())


def simulate_live_showdown(slate, projections, season, week, inactive):
    paths = historical_data_paths(season)
    weekly = []
    for path in (paths.player_files[-1], paths.team_files[-1]):
        with path.open(newline="", encoding="utf-8-sig") as handle:
            weekly.append(list(csv.DictReader(handle)))
    try:
        context = load_showdown_game_context(paths, slate, season, week)
    except (OSError, ValueError, KeyError):
        context = ShowdownGameContext()
    projected = {p.platform_id: p.projected_points for p in projections if p.platform_id}
    points, fallback = _simulate_points(
        slate, projections, projected, *weekly, week, inactive, draws=3000, context=context
    )
    return points, fallback, context.sources


def simulated_player_objectives(draws, player_ids, fixed_players):
    objectives = []
    for player_id in sorted(player_ids & draws[0].keys() - fixed_players.keys()):
        outcomes = sorted(draw[player_id] for draw in draws)
        objectives.append((player_id, mean(outcomes), outcomes[(9 * len(outcomes) - 1) // 10]))
    return tuple(objectives)


def rerank_live_showdown(slate, projections, lineups, season, week, inactive):
    points, fallback, sources = simulate_live_showdown(slate, projections, season, week, inactive)
    return (*rank_simulated_portfolio(lineups, points, fallback), sources)


def volume(row):
    return TeamVolume(int(row["attempts"]) + int(row["sacks_suffered"]), int(row["carries"]))


def player_workloads(rows):
    return {row["player_id"]: (int(row["targets"] or 0), int(row["carries"] or 0))
            for row in rows if row["position"] in {"QB", "RB", "FB", "WR", "TE"}}


def _roster_adjusted_target_rates(game_workloads, volumes, established_receiver_ids):
    """Downweight games missing an expected, established target earner."""
    weights = [0.5 if established_receiver_ids.difference(game) else 1.0 for game in game_workloads]
    dropbacks = sum(weight * sample.dropbacks for weight, sample in zip(weights, volumes, strict=True))
    targets = defaultdict(float)
    for weight, game in zip(weights, game_workloads, strict=True):
        for pid, (count, _) in game.items():
            targets[pid] += weight * count
    return targets, dropbacks


def team_inputs(history, players, *, established_receiver_ids=None):
    volumes = [volume(row) for row in history]
    totals = defaultdict(lambda: [0, 0])
    game_workloads = [players[game["game_id"], game["team"]] for game in history]
    for game in game_workloads:
        for player, (targets, carries) in game.items():
            totals[player][0] += targets
            totals[player][1] += carries
    # Counts normalized against shared residual capacity reproduce historical shares.
    dropbacks = sum(item.dropbacks for item in volumes)
    attempts = sum(item.rush_attempts for item in volumes)
    targets = {player: totals[player][0] for player in totals}
    if established_receiver_ids:
        targets, dropbacks = _roster_adjusted_target_rates(game_workloads, volumes, established_receiver_ids)
    roles = {player: ReceivingRole(1, count / dropbacks)
             for player, count in targets.items() if count and dropbacks}
    rushers = {player: carries for player, (_, carries) in totals.items() if carries}
    model = TeamWorkload(
        roles, rushers,
        max(1, dropbacks - sum(targets.values())) / max(1, dropbacks),
        max(1, attempts - sum(rushers.values())),
    )
    return volumes, model, totals


def rates(rows, goal_carries=0, goal_touchdowns=0):
    def total(column):
        return sum(float(row[column] or 0) for row in rows)

    catches, targets, carries = (total(name) for name in ("receptions", "targets", "carries"))
    rush_td_rate = (total("rushing_tds") + 1) / (carries + 40)
    return PlayerEfficiency(
        catch_probability=(catches + 10) / (targets + 16),
        yards_per_catch=(total("receiving_yards") + 88) / (catches + 8),
        receiving_td_per_catch=(total("receiving_tds") + 1) / (catches + 18),
        yards_per_carry=(total("rushing_yards") + 44) / (carries + 10),
        rushing_td_per_carry=rush_td_rate,
        goal_line_td_per_carry=(goal_touchdowns + 3) / (goal_carries + 10) if goal_carries else rush_td_rate,
    )


def name_without_suffix(name):
    return _normalized(re.sub(r"\s+(?:jr\.?|sr\.?|ii|iii|iv)$", "", name, flags=re.IGNORECASE))


def rerank_showdown(slate, projections, lineups, player_rows, team_rows, week, inactive, *,
                    draws, context=None):
    projected = {entry.player.platform_id: entry.projection.projected_points
                 for lineup in lineups for entry in lineup.entries}
    points, fallback = _simulate_points(
        slate, projections, projected, player_rows, team_rows, week, inactive,
        draws=draws, context=context,
    )
    return rank_simulated_portfolio(lineups, points, fallback)


def _simulate_points(slate, projections, projected, player_rows, team_rows, week, inactive, *,
                     draws, context, active_receiver_ids=None):
    workload, efficiency = simulate_showdown_opportunities(
        slate, projections, player_rows, team_rows, week, inactive,
        draws=draws, context=context, active_receiver_ids=active_receiver_ids,
    )
    modeled = {pid for side in efficiency for pid in (side.quarterback_id, *side.players)}
    fallback = {pid: 0.0 if pid in inactive else score for pid, score in projected.items() if pid not in modeled}
    points = score_showdown_draws(workload, *efficiency, slate.platform, specialist_points=[fallback] * draws)
    return points, {player.platform_id: player.name for player in slate.players
                    if player.platform_id in fallback}



def simulate_showdown_opportunities(slate, projections, player_rows, team_rows, week, inactive, *,
                                    draws, context=None, active_receiver_ids=None):
    """Draw offensive opportunities for both teams in sorted team order."""
    if len(slate.teams) != 2:
        raise ValueError("The workload simulator requires two teams")
    teams = tuple(sorted(slate.teams))
    context = context or ShowdownGameContext()
    historical_ids = {}
    by_game, by_player = defaultdict(list), defaultdict(list)
    by_name = {(p.team, _normalized(p.name)): p.platform_id for p in slate.players}
    aliases = defaultdict(set)
    for player in slate.players:
        aliases[player.team, name_without_suffix(player.name)].add(player.platform_id)
    for row in player_rows:
        team = row["team"]
        if team not in teams or int(row["week"]) >= week or row["season_type"] != "REG":
            continue
        platform_id = by_name.get((team, _normalized(row["player_display_name"])))
        if platform_id is None:
            matches = aliases[team, name_without_suffix(row["player_display_name"])]
            if len(matches) == 1:
                platform_id, = matches
        if platform_id:
            historical_ids[platform_id] = row["player_id"]
            row = {**row, "player_id": platform_id}
            by_game[row["game_id"], team].append(row)
            by_player[platform_id].append(row)
    stats = defaultdict(dict, {key: player_workloads(rows) for key, rows in by_game.items()})
    qb_projections = {projection.platform_id: projection.projected_points for projection in projections}

    volumes, models, efficiency = [], [], []
    for side, team in enumerate(teams):
        recent_games = sorted((row for row in team_rows if row["team"] == team
                          and row["season_type"] == "REG" and int(row["week"]) < week),
                         key=lambda row: int(row["week"]))[-5:]
        history = recent_games[-3:]
        if len(history) != 3:
            raise ValueError("Each team needs three prior team games")
        expected_receivers = {
            player.platform_id for player in slate.players
            if player.team == team and player.primary_position in {Position.WR, Position.TE}
            and player.platform_id in (active_receiver_ids or ())
            and player.platform_id not in inactive
        } if active_receiver_ids else None
        established_receivers = {
            pid for pid in (expected_receivers or ())
            if sum(stats[row["game_id"], team].get(pid, (0, 0))[0] >= 4
                   for row in recent_games) >= 2
        }
        samples, model, _ = team_inputs(history, stats, established_receiver_ids=established_receivers)
        quarterbacks = [p for p in slate.players if p.team == team and p.primary_position == Position.QB
                        and p.platform_id in qb_projections and p.platform_id not in inactive]
        if not quarterbacks:
            raise ValueError(f"No active archived quarterback projection for {team}")
        qb = max(quarterbacks, key=lambda p: qb_projections[p.platform_id])
        volumes.append(sorted(samples, key=lambda item: item.dropbacks + item.rush_attempts))
        goal_counts = (context.goal_carries or {}).get(team, {})
        goal_tds = (context.goal_touchdowns or {}).get(team, {})
        if goal_counts:
            carry_weights = model.carry_weights
            prior_scale = 10 / (sum(carry_weights.values()) + model.other_carry_weight)
            observed = {pid: goal_counts.get(historical_ids.get(pid), 0) for pid in carry_weights}
            model = replace(
                model,
                goal_line_weights={pid: observed[pid] + weight * prior_scale
                                   for pid, weight in carry_weights.items()},
                other_goal_line_carry_weight=(
                    sum(goal_counts.values()) - sum(observed.values())
                    + model.other_carry_weight * prior_scale
                ),
            )
        personnel = (context.passing_shares or {}).get(team, {})
        backs = {p.platform_id for p in slate.players
                 if p.team == team and p.primary_position == Position.RB}
        if personnel.get(None):
            model = replace(model, receiving_roles={
                pid: replace(role, targets_per_route=min(1, role.targets_per_route * (
                    0.95 + 0.10 * personnel[historical_ids[pid]] / personnel[None]
                ))) if pid in backs and historical_ids.get(pid) in personnel else role
                for pid, role in model.receiving_roles.items()
            })
        chart = (context.roles or {}).get(team)
        if chart:
            names = (chart.lead, chart.third_down, chart.two_minute, chart.goal_line)
            player_ids = {name: by_name.get((team, _normalized(name))) for name in names}
            third, hurry = context.passing_fractions[side] if context.passing_fractions else (0, 0)
            model = apply_backfield_roles(
                model, chart, player_ids, third_down_fraction=third, two_minute_fraction=hurry,
                role_multiplier=1.25,
            )
        models.append(model)
        efficiency.append(TeamEfficiency(
            qb.platform_id,
            {pid: rates(by_player[pid], goal_counts.get(historical_ids.get(pid), 0),
                        goal_tds.get(historical_ids.get(pid), 0))
             for pid in model.receiving_roles.keys() | model.carry_weights.keys()},
            PlayerEfficiency(catch_probability=0.40, yards_per_catch=9, receiving_td_per_catch=0.05),
            interception_per_incomplete=0.035,
        ))

    samples = context.volumes or list(zip(*volumes, strict=True))
    script_name = "score-aware game paths" if context.volumes else "recent team workload"
    workload = simulate_showdown_workload(
        [GameScript(script_name, 1, samples, *models)],
        inactive_away=frozenset(inactive), inactive_home=frozenset(inactive), draws=draws,
    )
    return workload, efficiency


def rank_simulated_portfolio(lineups, points, fallback):
    threshold = max(lineup.projected_points for lineup in lineups)
    ranked = rank_showdown_lineups(lineups, points, points_threshold=threshold)
    selected = {entry.player.platform_id for lineup in lineups for entry in lineup.entries}
    return ranked, threshold, tuple(name for pid, name in fallback.items() if pid in selected)
