"""Compare archived Showdown lineup orders on shared simulated offensive outcomes."""

import argparse
import csv
import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from nfl_showdown_workload_replay import read_rows
from retrospective_showdown import _normalized, _record, score_portfolio
from dfs_optimizer.models import ContestFormat, Sport
from dfs_optimizer.services.showdown_simulation import rerank_showdown
from dfs_optimizer.services.run_history import restore_run
from dfs_optimizer.backtesting import import_player_results_content


def archived_inputs(path):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        filename = next(name for name in archive.namelist() if name.endswith("historical-inputs.zip"))
        with zipfile.ZipFile(io.BytesIO(archive.read(filename))) as inputs:
            season = manifest["settings"]["nfl_target_season"]
            files = []
            for kind in ("players", "teams", "games"):
                basename = "games.csv" if kind == "games" else f"{kind}_{season}.csv"
                name = next(name for name in inputs.namelist() if Path(name).name == basename)
                files.append(list(csv.DictReader(io.StringIO(inputs.read(name).decode("utf-8-sig")))))
    return _record(path, manifest), files


def replay(archive, standings, schedule_path, draws):
    record, (player_rows, team_rows, _) = archived_inputs(archive)
    slate, projections, lineups, _, settings = restore_run(record)
    if slate.sport != Sport.NFL or slate.contest_format != ContestFormat.SINGLE_GAME:
        raise ValueError("Provide an NFL Showdown archive")
    season, week = settings["nfl_target_season"], settings["nfl_target_week"]
    game, = [row for row in read_rows(schedule_path)
             if int(row["season"]) == season and int(row["week"]) == week
             and slate.teams == {row["away_team"], row["home_team"]}]
    kickoff = datetime.fromisoformat(f"{game['gameday']}T{game['gametime']}").replace(
        tzinfo=ZoneInfo("America/New_York")
    )
    if record.created_at >= kickoff:
        raise ValueError("Archive was created at or after kickoff")

    contexts = {_normalized(row["player"]): row for row in settings.get("player_context", [])}
    inactive = set()
    for player in slate.players:
        context = contexts.get(_normalized(player.name), {})
        status = (context.get("injury_status") or player.status or "").upper()
        if context.get("active") is False or status in {"OUT", "INACTIVE", "IR", "INJURED RESERVE", "PRACTICE SQUAD"}:
            inactive.add(player.platform_id)
    ranked, threshold, fallback = rerank_showdown(
        slate, projections, lineups, player_rows, team_rows, week, inactive, draws=draws
    )
    ordered = sorted(lineups, key=lambda lineup: lineup.projected_points, reverse=True)

    content = standings.read_bytes()
    actual_names = {_normalized(result.name) for result in import_player_results_content(content, standings.name)}
    missing = {entry.player.name for lineup in lineups for entry in lineup.entries
               if _normalized(entry.player.name) not in actual_names and entry.player.platform_id not in inactive}
    if missing:
        raise ValueError(f"Standings missing candidate scores for {sorted(missing)}")
    field = score_portfolio(ordered, content, standings.name)
    print(record.run_id, game["game_id"], f"threshold={threshold:.2f}")
    print("Constant projection fallback:", ", ".join(fallback))
    for row in ranked:
        index = ordered.index(row.lineup)
        print(f"Archived projection rank {index + 1}: mean={row.mean_points:.1f} "
              f"P90={row.p90_points:.1f} clear={row.probability_reaching_threshold:.1%} "
              f"actual={field.scores[index]:.2f} contest rank={field.ranks[index]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("standings", type=Path)
    parser.add_argument("--schedule", type=Path, default=Path("data/cache/games.csv"))
    parser.add_argument("--draws", type=int, default=5000)
    args = parser.parse_args()
    replay(args.archive, args.standings, args.schedule, args.draws)
