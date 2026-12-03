"""Pregame-only play-by-play inputs for experimental NFL Showdown ranking."""

import csv
import gzip
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from random import Random
from statistics import mean
from tempfile import NamedTemporaryFile
from time import time
from zoneinfo import ZoneInfo

import requests

from dfs_optimizer.backtesting.play_calling import ScoreState, fit_play_calling
from dfs_optimizer.backtesting.rb_chart import BackfieldRoles, load_backfield_roles
from dfs_optimizer.backtesting.showdown_workload import TeamVolume


@dataclass(frozen=True)
class ShowdownGameContext:
    volumes: tuple[tuple[TeamVolume, TeamVolume], ...] = ()
    roles: dict[str, BackfieldRoles] | None = None
    goal_carries: dict | None = None
    goal_touchdowns: dict | None = None
    passing_shares: dict | None = None
    passing_fractions: tuple[tuple[float, float], ...] = ()
    sources: tuple[str, ...] = ()


def _refresh_play_by_play(path, season):
    """Refresh the public feed at most daily and keep a usable cached copy on failure."""
    if path.is_file() and time() - path.stat().st_mtime < 86400:
        return
    url = ("https://github.com/nflverse/nflverse-data/releases/download/pbp/"
           f"play_by_play_{season}.csv.gz")
    try:
        response = requests.get(url, timeout=8)
        response.raise_for_status()
    except requests.RequestException:
        return
    if not response.content.startswith(b"\x1f\x8b"):
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(response.content)
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _market(row):
    return float(row["total_line"]), float(row["spread_line"])


def _side(row, team):
    return team == row["home_team"]


def load_showdown_game_context(paths, slate, season, week, chart_path=None, *,
                              schedule_rows=None, as_of=None, refresh_play_by_play=True):
    if schedule_rows is None:
        with paths.games_file.open(newline="", encoding="utf-8-sig") as handle:
            schedule_rows = list(csv.DictReader(handle))
    rows = [row for row in schedule_rows if row["season"] == str(season)
            and row["game_type"] == "REG" and int(row["week"]) <= week]
    current = [row for row in rows if int(row["week"]) == week and row["gametime"]
               and {row["home_team"], row["away_team"]} == slate.teams]
    if len(current) != 1:
        return ShowdownGameContext()
    game = current[0]
    lock = datetime.fromisoformat(f"{game['gameday']}T{game['gametime']}").replace(
        tzinfo=ZoneInfo("America/New_York")
    )
    chart_path = chart_path or Path("data/backtests/nfl-rb-role-chart.csv")
    roles = load_backfield_roles(chart_path, min(lock, as_of or datetime.now(timezone.utc)), max_age=timedelta(days=10)) if chart_path.is_file() else {}
    roles = {team: roles[team] for team in sorted(slate.teams) if team in roles}
    sources = ("Dated RB role chart (" + ", ".join(roles) + ")",) if roles else ()
    pbp_path = paths.games_file.parent / f"play_by_play_{season}.csv.gz"
    if refresh_play_by_play:
        _refresh_play_by_play(pbp_path, season)
    if not pbp_path.is_file():
        return ShowdownGameContext(roles=roles, sources=sources)

    previous = {row["game_id"]: row for row in rows if int(row["week"]) < week
                and row["home_score"] and row["away_score"]}
    paths_by_game = defaultdict(Counter)
    plays = []
    goal_counts, goal_tds = defaultdict(Counter), defaultdict(Counter)
    game_goals = Counter()
    passing = defaultdict(Counter)
    passing_shares = defaultdict(Counter)
    participation_path = pbp_path.parent / f"pbp_participation_{season}.parquet"
    personnel = {}
    if participation_path.is_file():
        try:
            import pandas as pd

            records = pd.read_parquet(
                participation_path, columns=["nflverse_game_id", "play_id", "offense_players"]
            ).dropna()
            personnel = {
                (game_id, int(play_id)): names.split(";")
                for game_id, play_id, names in records.itertuples(index=False, name=None)
                if game_id in previous and names
            }
        except (OSError, ValueError, ImportError):
            pass
    with gzip.open(pbp_path, "rt", newline="") as handle:
        for row in csv.DictReader(handle):
            prior = previous.get(row["game_id"])
            team, quarter = row["posteam"], row["qtr"]
            if (prior is None or quarter not in {"1", "2", "3", "4"}
                    or not row["score_differential"] or row["play_type"] not in {"pass", "run"}
                    or team not in {prior["home_team"], prior["away_team"]}
                    or row["qb_spike"] == "1" or row["qb_kneel"] == "1"):
                continue
            dropback = row["qb_dropback"] == "1"
            run = row["rush_attempt"] == "1" and not dropback
            if not dropback and not run:
                continue
            quarter, margin = int(quarter), int(float(row["score_differential"]))
            plays.append((quarter, margin, run))
            game_id = row["game_id"]
            home = _side(prior, team)
            paths_by_game[game_id][home, quarter, margin] += 1
            if int(prior["week"]) < week - 5:
                continue
            if run and row["yardline_100"] and 0 < float(row["yardline_100"]) <= 5:
                game_goals[game_id, team] += 1
                player = row["rusher_player_id"]
                goal_counts[team][player] += 1
                goal_tds[team][player] += row["rush_touchdown"] == "1"
            if dropback:
                hurry = float(row["half_seconds_remaining"] or 999) <= 120 and margin <= 0
                third = not hurry and row["down"] in {"3", "4", "3.0", "4.0"}
                passing[team].update({"total": 1, "third": third, "hurry": hurry})
                on_field = personnel.get((game_id, int(float(row["play_id"]))), ())
                if on_field and (third or hurry):
                    passing_shares[team].update(on_field)
                    passing_shares[team][None] += 1

    teams = sorted(slate.teams)
    fractions = tuple(
        (passing[team]["third"] / max(1, passing[team]["total"]),
         passing[team]["hurry"] / max(1, passing[team]["total"])) for team in teams
    )
    samples = ()
    if plays and game["total_line"] and game["spread_line"]:
        total, spread = _market(game)
        candidates = [key for key in paths_by_game if previous[key]["total_line"]
                      and previous[key]["spread_line"]]
        candidates.sort(key=lambda key: sum(
            ((left - right) / scale) ** 2
            for left, right, scale in zip(_market(previous[key]), (total, spread), (5, 4), strict=True)
        ))
        analogs = candidates[:20]
        if analogs:
            model = fit_play_calling(plays)
            rng = Random(0)
            drawn = []
            market_goal_means = _goal_volume(previous, week, game, teams, paths_by_game, game_goals)
            for analog in analogs:
                team_paths = [
                    [ScoreState(q, margin, count) for (home, q, margin), count in paths_by_game[analog].items()
                     if home == _side(game, team)] for team in teams
                ]
                drawn.extend(tuple(model.draw_volume(path, rng) for path in team_paths) for _ in range(10))
            rates = [
                min(1, goals / max(1, mean(pair[i].rush_attempts for pair in drawn)))
                for i, goals in enumerate(market_goal_means)
            ]
            samples = tuple(tuple(
                TeamVolume(item.dropbacks, item.rush_attempts, sum(
                    rng.random() < rates[index] for _ in range(item.rush_attempts)
                )) for index, item in enumerate(pair)
            ) for pair in drawn)
    if samples:
        sources += ("Score-aware game paths", "Market-based goal-line volume")
    if goal_counts:
        sources += ("Recent inside-the-five carries",)
    if passing_shares:
        sources += ("Passing-down personnel",)
    return ShowdownGameContext(samples, roles, dict(goal_counts), dict(goal_tds),
                               dict(passing_shares), fractions, sources)


def _goal_volume(previous, week, game, teams, paths_by_game, game_goals):
    recent = {key: previous[key] for key in paths_by_game
              if int(previous[key]["week"]) >= week - 5
              and previous[key]["total_line"] and previous[key]["spread_line"]}

    def implied(row, team):
        total, spread = _market(row)
        return (total + (spread if _side(row, team) else -spread)) / 2

    population = [(row, team, game_goals[key, team]) for key, row in recent.items()
                  for team in (row["away_team"], row["home_team"])]
    estimates = []
    for team in teams:
        target = implied(game, team)
        analogs = sorted(population, key=lambda item: abs(implied(item[0], item[1]) - target))[:30]
        estimates.append(mean(item[2] for item in analogs) if analogs else 0)
    return estimates
