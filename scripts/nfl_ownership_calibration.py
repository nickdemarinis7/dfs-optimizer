from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import zipfile

from dfs_optimizer.backtesting import (
    evaluate_projections,
    import_contest_results_content,
)
from dfs_optimizer.models import ContestFormat, Sport
from dfs_optimizer.services.ownership import calibrate_estimated_ownership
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
from retrospective_showdown import _record


def _correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) < 2:
        return None
    left_mean = statistics.fmean(left)
    right_mean = statistics.fmean(right)
    numerator = sum(
        (x - left_mean) * (y - right_mean)
        for x, y in zip(left, right, strict=True)
    )
    denominator = (
        sum((value - left_mean) ** 2 for value in left)
        * sum((value - right_mean) ** 2 for value in right)
    ) ** .5
    return numerator / denominator if denominator else None


def _metrics(projections, actuals) -> dict:
    result = evaluate_projections(projections, actuals)
    return {
        "samples": result.ownership_samples,
        "mae": result.ownership_mean_absolute_error,
        "bias": result.ownership_mean_error,
        "correlation": result.ownership_correlation,
    }


def _matched_slates(
    roots: tuple[Path, ...], contest_format: ContestFormat
) -> tuple[dict, ...]:
    salary_slates = _load_slates(_salary_files(roots))
    runs = _load_runs(_run_files(roots))
    selected = {}
    for result_path in _result_files(roots):
        try:
            matched = _match_slate(result_path, salary_slates)
        except (OSError, ValueError, KeyError):
            continue
        if matched is None:
            continue
        results, _salary_path, slate, _coverage = matched
        if slate.sport != Sport.NFL or slate.contest_format != contest_format:
            continue
        slate_names = frozenset(_normalize(player.name) for player in slate.players)
        candidates = [
            run for run in runs
            if run["slate"].platform == slate.platform
            and run["slate"].contest_format == contest_format
            and len(slate_names & run["names"])
            / max(1, len(slate_names | run["names"])) >= .90
        ]
        if not candidates:
            continue
        run = max(candidates, key=lambda item: item["created"])
        item = {
            "run": run,
            "result_path": result_path,
            "results": results,
            "field_size": len(results.scored_entries),
        }
        prior = selected.get(run["run_id"])
        if prior is None or item["field_size"] > prior["field_size"]:
            selected[run["run_id"]] = item
    output = []
    for item in selected.values():
        run = item["run"]
        try:
            with zipfile.ZipFile(run["path"]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            slate, projections, _, _, _ = restore_run(
                _record(run["path"], manifest)
            )
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            continue
        actuals = item["results"].players
        metrics = _metrics(projections, actuals)
        if metrics["samples"] < 20:
            continue
        actual_by_name = {_normalize(player.name): player for player in actuals}
        players_by_id = {player.platform_id: player for player in slate.players}
        rows = []
        for projection in projections:
            actual = actual_by_name.get(_normalize(projection.name))
            player = players_by_id.get(projection.platform_id)
            if (
                actual is None or player is None
                or projection.projected_ownership is None
            ):
                continue
            rows.append({
                "player": projection.name,
                "position": player.primary_position.value,
                "salary": player.salary,
                "projected_points": projection.projected_points,
                "actual_points": actual.fantasy_points,
                "projected_ownership": projection.projected_ownership,
                "actual_ownership": actual.drafted_percent,
                "value_per_thousand": (
                    projection.projected_points / max(1, player.salary / 1000)
                ),
            })
        output.append({
            **item,
            "slate": slate,
            "projections": projections,
            "actuals": actuals,
            "baseline": metrics,
            "calibration_record": {
                "run_id": run["run_id"],
                "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                "platform": slate.platform.value,
                "sport": slate.sport.value,
                "contest_format": slate.contest_format.value,
                "salary_source": slate.source_name,
                "field_size": item["field_size"],
                "projection_metrics": {
                    "ownership_samples": metrics["samples"],
                    "ownership_mae": metrics["mae"],
                    "ownership_bias": metrics["bias"],
                    "ownership_correlation": metrics["correlation"],
                },
                "player_calibration": rows,
            },
        })
    return tuple(output)


def build_report(
    items: tuple[dict, ...], contest_format: ContestFormat
) -> tuple[str, tuple[dict, ...], bool]:
    records = tuple(item["calibration_record"] for item in items)
    rows = []
    for item in items:
        training = tuple(
            record for record in records
            if record["run_id"] != item["run"]["run_id"]
        )
        calibrated, calibration = calibrate_estimated_ownership(
            item["slate"], item["projections"], training
        )
        corrected = _metrics(calibrated, item["actuals"])
        rows.append({
            "platform": item["slate"].platform.value,
            "run": item["run"]["run_id"],
            "baseline": item["baseline"],
            "corrected": corrected,
            "applied": calibration.applied,
            "training_slates": calibration.slate_records,
            "training_samples": calibration.player_samples,
        })
    lines = [
        f"# NFL {contest_format.value.replace('_', ' ').title()} ownership calibration audit",
        "",
        "Leave-one-slate-out validation: each ownership forecast is corrected "
        "using only the other saved slates from the same platform and format.",
        "",
        "| Platform | Run | Training slates | Players | Baseline MAE | Calibrated MAE | MAE change | Baseline corr. | Calibrated corr. |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in sorted(rows, key=lambda value: (value["platform"], value["run"])):
        baseline = row["baseline"]
        corrected = row["corrected"]
        lines.append(
            f"| {row['platform']} | {row['run']} | {row['training_slates']} | "
            f"{baseline['samples']} | {baseline['mae']:.2f} | "
            f"{corrected['mae']:.2f} | "
            f"{corrected['mae'] - baseline['mae']:+.2f} | "
            f"{baseline['correlation']:.3f} | {corrected['correlation']:.3f} |"
        )
    lines.extend(("", "## Aggregate", ""))
    platform_improvements = []
    for platform in sorted({row["platform"] for row in rows}):
        group = [row for row in rows if row["platform"] == platform]
        baseline_errors = [row["baseline"]["mae"] for row in group]
        corrected_errors = [row["corrected"]["mae"] for row in group]
        before_mean = statistics.fmean(baseline_errors)
        after_mean = statistics.fmean(corrected_errors)
        platform_improvements.append(after_mean < before_mean)
        lines.append(
            f"- **{platform.title()}**: {len(group)} slates; mean ownership MAE "
            f"{before_mean:.2f} → {after_mean:.2f}; calibration improved "
            f"{sum(after < before for before, after in zip(baseline_errors, corrected_errors, strict=True))} "
            f"of {len(group)} held-out slates."
        )
    supported = bool(platform_improvements) and all(platform_improvements)
    lines.extend((
        "",
        "## Decision",
        "",
        (
            "The held-out aggregate improved on every platform, so the generated "
            "JSON ledger is eligible for automatic live calibration."
            if supported else
            "The held-out aggregate did not improve on every platform. **Do not "
            "enable this calibration ledger in live generation.**"
        ),
        "Calibration remains platform- and format-specific.",
        "",
    ))
    return "\n".join(lines), records, supported


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--repo-backtests", type=Path, default=Path("data/backtests"))
    parser.add_argument(
        "--contest-format",
        choices=(ContestFormat.CLASSIC.value, ContestFormat.SINGLE_GAME.value),
        default=ContestFormat.CLASSIC.value,
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("data/backtests/nfl-ownership-calibration.md"),
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=Path("data/calibration/nfl-classic-season.json"),
    )
    args = parser.parse_args()
    contest_format = ContestFormat(args.contest_format)
    report, records, supported = build_report(
        _matched_slates((args.downloads, args.repo_backtests), contest_format),
        contest_format,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")
    if supported:
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
        args.ledger.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    elif args.ledger.exists():
        args.ledger.unlink()
    print(report)


if __name__ == "__main__":
    main()
