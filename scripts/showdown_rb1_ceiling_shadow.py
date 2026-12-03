from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import statistics
import zipfile

from dfs_optimizer.models import ContestFormat, Position
from dfs_optimizer.services.run_history import restore_run

from nfl_ownership_calibration import _matched_slates
from retrospective_showdown import (
    _record,
    regenerate_current_portfolio,
    score_portfolio,
)


def _mean(values) -> float:
    return statistics.fmean(values) if values else 0.0


def build_report(roots: tuple[Path, ...]) -> str:
    rows = []
    failures = []
    for item in _matched_slates(roots, ContestFormat.SINGLE_GAME):
        run = item["run"]
        result_path = item["result_path"]
        try:
            with zipfile.ZipFile(run["path"]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            slate, projections, _, _, settings = restore_run(
                _record(run["path"], manifest)
            )
            baseline = regenerate_current_portfolio(
                slate,
                projections,
                settings,
                showdown_rb1_ceiling_guard=False,
                showdown_fast_replay=True,
            )
            guarded = regenerate_current_portfolio(
                slate,
                projections,
                settings,
                showdown_rb1_ceiling_guard=True,
                showdown_fast_replay=True,
            )
            if not baseline or not guarded:
                raise ValueError("replay produced no lineups")
            baseline_result = score_portfolio(
                baseline, result_path.read_bytes(), result_path.name
            )
            guarded_result = score_portfolio(
                guarded, result_path.read_bytes(), result_path.name
            )
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            failures.append(f"{run['path'].name}: {exc}")
            continue
        baseline_rb_multipliers = sum(
            lineup.entries[0].player.primary_position == Position.RB
            for lineup in baseline
        )
        guarded_rb_multipliers = sum(
            lineup.entries[0].player.primary_position == Position.RB
            for lineup in guarded
        )
        rows.append({
            "platform": slate.platform.value,
            "run": run["run_id"],
            "baseline_count": len(baseline),
            "guarded_count": len(guarded),
            "baseline_best": min(baseline_result.top_percentages),
            "guarded_best": min(guarded_result.top_percentages),
            "baseline_average": _mean(baseline_result.top_percentages),
            "guarded_average": _mean(guarded_result.top_percentages),
            "baseline_score": max(baseline_result.scores),
            "guarded_score": max(guarded_result.scores),
            "baseline_rb_multipliers": baseline_rb_multipliers,
            "guarded_rb_multipliers": guarded_rb_multipliers,
        })

    lines = [
        "# Showdown RB1 ceiling safeguard shadow backtest",
        "",
        "Each saved slate was replayed twice from identical archived inputs. "
        "The guarded replay changes only the upper tail of an active RB1 with "
        "two current prop markets; median projections remain unchanged.",
        "",
        "| Platform | Run | Best finish change | Best score change | Average finish change | RB multiplier change | Lineups |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in sorted(rows, key=lambda value: (value["platform"], value["run"])):
        lines.append(
            f"| {row['platform']} | {row['run']} | "
            f"{row['guarded_best'] - row['baseline_best']:+.1f} pp | "
            f"{row['guarded_score'] - row['baseline_score']:+.2f} | "
            f"{row['guarded_average'] - row['baseline_average']:+.1f} pp | "
            f"{row['baseline_rb_multipliers']} → {row['guarded_rb_multipliers']} | "
            f"{row['baseline_count']} → {row['guarded_count']} |"
        )
    lines.extend(("", "## Aggregate", ""))
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["platform"]].append(row)
    supported = bool(grouped)
    for platform, items in sorted(grouped.items()):
        better = sum(row["guarded_best"] < row["baseline_best"] for row in items)
        worse = sum(row["guarded_best"] > row["baseline_best"] for row in items)
        mean_score_change = _mean([
            row["guarded_score"] - row["baseline_score"] for row in items
        ])
        mean_finish_change = _mean([
            row["guarded_best"] - row["baseline_best"] for row in items
        ])
        supported &= mean_score_change >= 0 and better >= worse
        lines.append(
            f"- **{platform.title()}**: {len(items)} slates; better {better}, "
            f"worse {worse}; mean best-score change {mean_score_change:+.2f}; "
            f"mean best-finish change {mean_finish_change:+.1f} percentage points."
        )
    lines.extend((
        "",
        "## Decision",
        "",
        (
            "The safeguard is supported across platforms and may be enabled."
            if supported else
            "The safeguard is not consistently supported across platforms and "
            "should remain disabled."
        ),
    ))
    if failures:
        lines.extend(("", "## Replay failures", ""))
        lines.extend(f"- {failure}" for failure in failures)
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--repo-backtests", type=Path, default=Path("data/backtests"))
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/backtests/showdown-rb1-ceiling-shadow.md"),
    )
    args = parser.parse_args()
    report = build_report((args.downloads, args.repo_backtests))
    args.output.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
