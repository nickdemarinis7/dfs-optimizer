"""Compare joint Showdown selection with and without opposing-DST candidates."""
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from dfs_optimizer.models import ContestFormat, Position
from dfs_optimizer.services.scenarios import simulate_lineups
from nfl_ownership_calibration import _matched_slates
import retrospective_showdown as replay


def replay_portfolio(slate, projections, settings, qb_id):
    selector = replay.generate_single_game_3max_portfolio
    diagnostics = []

    def select(*args, **kwargs):
        return selector(
            *args, **kwargs, opposing_defense_qb_id=qb_id,
            candidate_diagnostics=diagnostics,
        )

    with patch.object(replay, "generate_single_game_3max_portfolio", select):
        portfolio = replay.regenerate_current_portfolio(slate, projections, settings)
    return portfolio, diagnostics[0]


def main():
    downloads = Path.home() / "Downloads"
    samples = {
        item["run"]["run_id"]: (item["run"]["path"], item["result_path"])
        for item in _matched_slates((downloads, Path("data/backtests")), ContestFormat.SINGLE_GAME)
    }
    print(f"Matched runs: {len(samples)}", flush=True)
    for run_id, (path, standings) in sorted(samples.items(), reverse=True):
        try:
            with ZipFile(path) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            slate, projections, original, _, settings = replay.restore_run(
                replay._record(path, manifest)
            )
            exposure = Counter(
                entry.player.platform_id
                for lineup in original for entry in lineup.entries
                if entry.player.primary_position == Position.QB
            ).most_common(2)
            if len(original) != 3 or not exposure or exposure[0][1] < 2:
                continue
            if len(exposure) == 2 and exposure[0][1] == exposure[1][1]:
                continue
            qb_id = exposure[0][0]
            qb = next(player for player in slate.players if player.platform_id == qb_id)
            baseline, control = replay_portfolio(slate, projections, settings, None)
            seeded, treatment = replay_portfolio(slate, projections, settings, qb_id)
            content = standings.read_bytes()
            row = {"run": run_id, "qb": qb.name,
                   "added": treatment.get("opposing_defense_candidates_added", 0)}
            for label, portfolio, trace in (
                ("baseline", baseline, control), ("seeded", seeded, treatment),
            ):
                scores = replay.score_portfolio(portfolio, content, standings.name)
                row[label] = {
                    "status": trace["status"],
                    "count": len(portfolio),
                    "best_top_percent": round(min(scores.top_percentages), 3) if portfolio else None,
                    "best_score": max(scores.scores) if portfolio else None,
                    "min_p90": round(min(
                        item.p90 for item in simulate_lineups(portfolio, simulations=5000)
                    ), 2) if portfolio else None,
                    "coverage": any(
                        any(entry.player.team == qb.opponent
                            and entry.player.primary_position == Position.DST
                            for entry in lineup.entries)
                        and all(entry.player.platform_id != qb_id for entry in lineup.entries)
                        for lineup in portfolio
                    ),
                }
            print(json.dumps(row), flush=True)
        except (OSError, ValueError, KeyError, replay.LineupOptimizationError) as error:
            print(json.dumps({"run": run_id, "error": str(error)}), flush=True)


if __name__ == "__main__":
    main()
