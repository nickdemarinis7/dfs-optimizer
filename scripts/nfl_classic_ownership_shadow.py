from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import statistics

from dfs_optimizer.models import ContestFormat, Platform
from dfs_optimizer.services.run_history import restore_run

from nfl_season_results import (
    _load_runs,
    _load_slates,
    _match_slate,
    _normalize,
    _result_files,
    _run_files,
    _salary_files,
)
from retrospective_showdown import (
    _record,
    regenerate_current_portfolio,
    score_portfolio,
)


def _mean(values) -> float:
    return statistics.fmean(values) if values else 0.0


def _portfolio_profile(lineups) -> dict[str, float]:
    ownership = [
        entry.projection.projected_ownership or 0
        for lineup in lineups
        for entry in lineup.entries
    ]
    lineup_ownership = [
        _mean([
            entry.projection.projected_ownership or 0
            for entry in lineup.entries
        ])
        for lineup in lineups
    ]
    low_owned = [
        sum(
            (entry.projection.projected_ownership or 0) < 5
            for entry in lineup.entries
        )
        for lineup in lineups
    ]
    return {
        "average_ownership": _mean(ownership),
        "minimum_lineup_average": min(lineup_ownership),
        "average_low_owned": _mean(low_owned),
        "maximum_low_owned": max(low_owned),
    }


def _matched_records(roots: tuple[Path, ...]) -> tuple[dict, ...]:
    slates = _load_slates(_salary_files(roots))
    runs = _load_runs(_run_files(roots))
    records_by_run = {}
    for result_path in _result_files(roots):
        try:
            matched = _match_slate(result_path, slates)
        except (OSError, ValueError, KeyError):
            continue
        if matched is None:
            continue
        results, _salary_path, slate, coverage = matched
        if slate.contest_format != ContestFormat.CLASSIC:
            continue
        slate_names = frozenset(_normalize(player.name) for player in slate.players)
        candidates = [
            run
            for run in runs
            if run["slate"].platform == slate.platform
            and run["slate"].contest_format == ContestFormat.CLASSIC
            and len(slate_names & run["names"])
            / max(1, len(slate_names | run["names"]))
            >= .90
        ]
        if not candidates:
            continue
        run = max(candidates, key=lambda item: item["created"])
        record = {
            "run": run,
            "result_path": result_path,
            "field_size": len(results.scored_entries),
            "coverage": coverage,
        }
        prior = records_by_run.get(run["run_id"])
        if prior is None or record["field_size"] > prior["field_size"]:
            records_by_run[run["run_id"]] = record
    return tuple(records_by_run.values())


def build_report(roots: tuple[Path, ...]) -> str:
    rows = []
    failures = []
    for item in _matched_records(roots):
        run = item["run"]
        result_path = item["result_path"]
        try:
            import zipfile
            import json

            with zipfile.ZipFile(run["path"]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            record = _record(run["path"], manifest)
            slate, projections, _saved, _, settings = restore_run(record)
            ownership_coverage = sum(
                projection.projected_ownership is not None
                for projection in projections
            ) / max(1, len(projections))
            legacy = regenerate_current_portfolio(
                slate,
                projections,
                settings,
                classic_ownership_guard=False,
                classic_fast_replay=True,
            )
            guarded = regenerate_current_portfolio(
                slate,
                projections,
                settings,
                classic_ownership_guard=ownership_coverage >= .75,
                classic_fast_replay=True,
            )
            if len(legacy) != 3 or len(guarded) != 3:
                raise ValueError("replay did not produce three lineups")
            legacy_result = score_portfolio(
                legacy, result_path.read_bytes(), result_path.name
            )
            guarded_result = score_portfolio(
                guarded, result_path.read_bytes(), result_path.name
            )
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            failures.append(f"{run['path'].name}: {exc}")
            continue
        legacy_profile = _portfolio_profile(legacy)
        guarded_profile = _portfolio_profile(guarded)
        relaxation = (
            "skipped—coverage below 75%"
            if ownership_coverage < .75
            else "low-owned allowance"
            if guarded_profile["maximum_low_owned"] > 2
            else "none"
        )
        rows.append({
            "platform": slate.platform.value,
            "run": run["run_id"],
            "result": result_path.name,
            "field_size": item["field_size"],
            "legacy_best": min(legacy_result.top_percentages),
            "guarded_best": min(guarded_result.top_percentages),
            "legacy_average": _mean(legacy_result.top_percentages),
            "guarded_average": _mean(guarded_result.top_percentages),
            "legacy_score": max(legacy_result.scores),
            "guarded_score": max(guarded_result.scores),
            "legacy_ownership": legacy_profile["average_ownership"],
            "guarded_ownership": guarded_profile["average_ownership"],
            "legacy_low_owned": legacy_profile["average_low_owned"],
            "guarded_low_owned": guarded_profile["average_low_owned"],
            "relaxation": relaxation,
        })

    lines = [
        "# NFL Classic ownership-guard shadow backtest",
        "",
        "Each saved slate was rebuilt twice from the same archived salary file, "
        "projections, and context: legacy ownership behavior and the new automatic "
        "ownership guard. Both portfolios use the same deterministic sequential "
        "three-lineup audit path and were scored against the same final standings.",
        "",
    ]
    if not rows:
        lines.append("No eligible saved NFL Classic slates could be replayed.")
    else:
        lines.extend((
            "| Platform | Run | Field | Legacy best | Guarded best | Score change | Legacy avg finish | Guarded avg finish | Own. change | Sub-5% change | Relaxation |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ))
        for row in sorted(rows, key=lambda value: (value["platform"], value["run"])):
            lines.append(
                f"| {row['platform']} | {row['run']} | {row['field_size']:,} | "
                f"top {row['legacy_best']:.1f}% | top {row['guarded_best']:.1f}% | "
                f"{row['guarded_score'] - row['legacy_score']:+.2f} | "
                f"top {row['legacy_average']:.1f}% | top {row['guarded_average']:.1f}% | "
                f"{row['legacy_ownership']:.2f} → {row['guarded_ownership']:.2f} | "
                f"{row['legacy_low_owned']:.2f} → {row['guarded_low_owned']:.2f} | "
                f"{row['relaxation']} |"
            )
        lines.extend(("", "## Aggregate", ""))
        lines.append(
            "| Platform | Slates | Better best lineup | Mean score change | "
            "Median best finish change | Average ownership change | Sub-5% change |"
        )
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        grouped = defaultdict(list)
        for row in rows:
            grouped[row["platform"]].append(row)
        for platform, items in sorted(grouped.items()):
            lines.append(
                f"| {platform} | {len(items)} | "
                f"{sum(row['guarded_best'] < row['legacy_best'] for row in items)}/{len(items)} | "
                f"{_mean([row['guarded_score'] - row['legacy_score'] for row in items]):+.2f} | "
                f"{statistics.median(row['guarded_best'] - row['legacy_best'] for row in items):+.1f} pp | "
                f"{_mean([row['guarded_ownership'] - row['legacy_ownership'] for row in items]):+.2f} pp | "
                f"{_mean([row['guarded_low_owned'] - row['legacy_low_owned'] for row in items]):+.2f} |"
            )
        relaxations = defaultdict(int)
        for row in rows:
            relaxations[row["relaxation"]] += 1
        lines.extend((
            "",
            "Guard relaxation frequency: "
            + ", ".join(f"{key}: {value}" for key, value in sorted(relaxations.items())),
        ))
        usable = [
            row for row in rows
            if not row["relaxation"].startswith("skipped")
        ]
        improved = sum(
            row["guarded_best"] < row["legacy_best"] for row in usable
        )
        ownership_change = _mean([
            row["guarded_ownership"] - row["legacy_ownership"]
            for row in usable
        ])
        lines.extend((
            "",
            "## Decision",
            "",
            f"The guard improved the best lineup on **{improved} of "
            f"{len(usable)}** usable slates and changed average projected "
            f"ownership by **{ownership_change:+.2f} percentage points**.",
            "",
            "**Do not enable the hard ownership guard in live generation yet.** "
            "The season-level actual-ownership audit identifies excessive "
            "contrarianism, but the archived projected-ownership values do not "
            "track that signal closely enough for a hard threshold to solve it. "
            "Calibrating estimated ownership against final contest ownership is "
            "the required next step.",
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
        default=Path("data/backtests/nfl-classic-ownership-shadow.md"),
    )
    args = parser.parse_args()
    report = build_report((args.downloads, args.repo_backtests))
    args.output.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
