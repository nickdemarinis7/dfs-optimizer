from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import fields
from datetime import datetime
import csv
import io
import json
from pathlib import Path
import re
import statistics
import zipfile

from dfs_optimizer.backtesting import import_contest_results_content
from dfs_optimizer.models import ContestFormat, Platform, Sport
from dfs_optimizer.rules import classic_rules_for, single_game_rules_for
from dfs_optimizer.services.results_review import (
    WinnerStrategyBand,
    analyze_winner_strategies,
)
from dfs_optimizer.services.slates import load_uploaded_salary_file


SALARY_PATTERNS = ("DKSalaries*.csv", "FanDuel-*-players-list.csv")
RESULT_PATTERNS = ("contest-standings-*.zip", "13*-*.csv")
METRICS = tuple(
    field.name for field in fields(WinnerStrategyBand)
    if field.name not in {"label", "unique_lineups", "average_score"}
)


def _normalize(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


def _contest_key(path: Path) -> str:
    match = re.search(r"contest-standings-(\d+)", path.name)
    if match:
        return f"dk-{match.group(1)}"
    match = re.match(r"(\d+)-", path.name)
    return f"fd-{match.group(1)}" if match else path.stem


def _salary_files(roots: tuple[Path, ...]) -> tuple[Path, ...]:
    found = set()
    for root in roots:
        if not root.exists():
            continue
        for pattern in SALARY_PATTERNS:
            found.update(root.rglob(pattern))
    return tuple(sorted(found))


def _result_files(roots: tuple[Path, ...]) -> tuple[Path, ...]:
    chosen: dict[str, Path] = {}
    for root in roots:
        if not root.exists():
            continue
        for pattern in RESULT_PATTERNS:
            for path in root.rglob(pattern):
                key = _contest_key(path)
                prior = chosen.get(key)
                if prior is None or path.stat().st_size > prior.stat().st_size:
                    chosen[key] = path
    return tuple(sorted(chosen.values()))


def _run_files(roots: tuple[Path, ...]) -> tuple[Path, ...]:
    chosen = {}
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.zip"):
            try:
                with zipfile.ZipFile(path) as archive:
                    names = set(archive.namelist())
                    if not {"manifest.json", "lineups.csv", "projections.csv"} <= names:
                        continue
                    manifest = json.loads(archive.read("manifest.json"))
            except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError):
                continue
            if manifest.get("sport") != Sport.NFL.value:
                continue
            key = manifest.get("run_id") or path.name
            prior = chosen.get(key)
            if prior is None or path.stat().st_size > prior.stat().st_size:
                chosen[key] = path
    return tuple(chosen.values())


def _load_slates(paths: tuple[Path, ...]):
    output = []
    signatures = set()
    for path in paths:
        try:
            slate = load_uploaded_salary_file(path.name, path.read_bytes())
        except (OSError, ValueError):
            continue
        if slate.sport != Sport.NFL:
            continue
        signature = (
            slate.platform,
            slate.contest_format,
            frozenset(_normalize(player.name) for player in slate.players),
        )
        if signature in signatures:
            continue
        signatures.add(signature)
        output.append((path, slate, signature[2]))
    return tuple(output)


def _platform(path: Path) -> Platform:
    return Platform.DRAFTKINGS if path.suffix.casefold() == ".zip" else Platform.FANDUEL


def _format(results) -> ContestFormat:
    positions = {player.position.upper() for player in results.players}
    lineup_text = " ".join(
        part for entry in results.entries[:1] for part in entry.lineup
    ).upper()
    fanduel_single_game_shape = (
        bool(results.entries)
        and 1 < len(results.entries[0].lineup) <= 6
    )
    return (
        ContestFormat.SINGLE_GAME
        if positions & {"CPT", "MVP"}
        or re.search(r"(^|\s)(CPT|MVP)\s", lineup_text)
        or fanduel_single_game_shape
        else ContestFormat.CLASSIC
    )


def _match_slate(path: Path, slates):
    results = import_contest_results_content(path.read_bytes(), path.name)
    platform = _platform(path)
    contest_format = _format(results)
    result_names = {_normalize(player.name) for player in results.players}
    candidates = []
    for salary_path, slate, names in slates:
        if slate.platform != platform or slate.contest_format != contest_format:
            continue
        coverage = len(result_names & names) / max(1, len(result_names))
        candidates.append((coverage, salary_path, slate))
    if not candidates:
        return None
    coverage, salary_path, slate = max(candidates, key=lambda item: item[0])
    return (results, salary_path, slate, coverage) if coverage >= .70 else None


def _mean(values):
    clean = [value for value in values if value is not None]
    return statistics.fmean(clean) if clean else None


def _load_runs(paths: tuple[Path, ...]):
    output = []
    for path in paths:
        try:
            with zipfile.ZipFile(path) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                salary_names = [
                    name for name in archive.namelist() if name.startswith("salary/")
                ]
                if len(salary_names) != 1:
                    continue
                slate = load_uploaded_salary_file(
                    Path(salary_names[0]).name, archive.read(salary_names[0])
                )
                rows = list(csv.reader(io.StringIO(
                    archive.read("lineups.csv").decode("utf-8-sig")
                )))
                projections = {
                    _normalize(row["name"]): float(row["projected_points"])
                    for row in csv.DictReader(io.StringIO(
                        archive.read("projections.csv").decode("utf-8-sig")
                    ))
                }
                p90_by_name = {
                    _normalize(row["name"]): float(row["p90"])
                    for row in csv.DictReader(io.StringIO(
                        archive.read("projections.csv").decode("utf-8-sig")
                    ))
                    if row.get("p90")
                }
                stages = {}
                stage_path = "inputs/nfl-projection-stages.json"
                if stage_path in archive.namelist():
                    snapshot = json.loads(archive.read(stage_path))
                    if snapshot.get("schema_version") == 1:
                        stages = {
                            stage: {
                                row["platform_id"]: float(row["projected_points"])
                                for row in values if row.get("platform_id")
                            }
                            for stage, values in snapshot["stages"].items()
                        }
        except (OSError, ValueError, KeyError, zipfile.BadZipFile, json.JSONDecodeError):
            continue
        players_by_id = {player.platform_id: player for player in slate.players}
        players_by_name = {_normalize(player.name): player for player in slate.players}
        lineups = []
        for values in rows[1:]:
            lineup = []
            for index, value in enumerate(values):
                if slate.platform == Platform.FANDUEL:
                    player = players_by_id.get(value)
                else:
                    match = re.search(r"^(.*) \(([^()]*)\)$", value)
                    player = (
                        players_by_id.get(match.group(2))
                        or players_by_name.get(_normalize(match.group(1)))
                        if match else None
                    )
                if player is None:
                    break
                lineup.append((player, 1.5 if slate.contest_format == ContestFormat.SINGLE_GAME and index == 0 else 1.0))
            else:
                lineups.append(tuple(lineup))
        if not lineups:
            continue
        output.append({
            "path": path,
            "slate": slate,
            "names": frozenset(_normalize(player.name) for player in slate.players),
            "created": datetime.fromisoformat(manifest["created_at_utc"]),
            "lineups": tuple(lineups),
            "projections": projections,
            "p90": p90_by_name,
            "stages": stages,
            "run_id": manifest.get("run_id") or path.stem,
        })
    return tuple(output)


def _portfolio_audit(contests, runs):
    records_by_run = {}
    for path, results, slate, _report in contests:
        names = frozenset(_normalize(player.name) for player in slate.players)
        candidates = [
            run for run in runs
            if run["slate"].platform == slate.platform
            and run["slate"].contest_format == slate.contest_format
            and len(names & run["names"]) / max(1, len(names | run["names"])) >= .90
        ]
        if not candidates:
            continue
        run = max(candidates, key=lambda item: item["created"])
        actuals = {
            _normalize(player.name): player.fantasy_points
            for player in results.players
        }
        ownership = {
            _normalize(player.name): player.drafted_percent
            for player in results.players
        }
        field_scores = [
            entry.points for entry in results.scored_entries if entry.points is not None
        ]
        scores = []
        zero_slots = 0
        selected_slots = 0
        player_errors = {}
        construction = []
        for lineup in run["lineups"]:
            score = 0.0
            for player, multiplier in lineup:
                actual = actuals.get(_normalize(player.name))
                if actual is None:
                    break
                score += actual * multiplier
                selected_slots += 1
                zero_slots += actual == 0
                projected = run["projections"].get(_normalize(player.name))
                if projected is not None:
                    player_errors[player.name] = projected - actual
            else:
                scores.append(score)
                players = [player for player, _ in lineup]
                quarterbacks = [
                    player for player in players
                    if player.primary_position.value == "QB"
                ]
                qb_stack = any(
                    teammate.team == quarterback.team
                    and teammate.primary_position.value in {"WR", "TE"}
                    and teammate.platform_id != quarterback.platform_id
                    for quarterback in quarterbacks for teammate in players
                )
                bring_back = any(
                    opponent.team == quarterback.opponent
                    and opponent.primary_position.value in {"RB", "WR", "TE"}
                    for quarterback in quarterbacks for opponent in players
                )
                multiplier = players[0] if slate.contest_format == ContestFormat.SINGLE_GAME else None
                receiver_multiplier_qb_pair = (
                    any(qb.team == multiplier.team for qb in quarterbacks)
                    if multiplier is not None
                    and multiplier.primary_position.value in {"WR", "TE"}
                    else None
                )
                rules = (
                    single_game_rules_for(slate.platform)
                    if slate.contest_format == ContestFormat.SINGLE_GAME
                    else classic_rules_for(slate.platform, slate.sport)
                )
                salary_used = sum(
                    (
                        player.multiplier_salary
                        if index == 0
                        and slate.contest_format == ContestFormat.SINGLE_GAME
                        and player.multiplier_salary is not None
                        else player.salary
                    )
                    for index, player in enumerate(players)
                )
                construction.append({
                    "salary_left": rules.salary_cap - salary_used,
                    "average_ownership": _mean([
                        ownership.get(_normalize(player.name)) for player in players
                    ]),
                    "qb_stack": qb_stack,
                    "bring_back": bring_back,
                    "double_te": sum(player.primary_position.value == "TE" for player in players) >= 2,
                    "low_owned": sum(ownership.get(_normalize(player.name), 100) < 5 for player in players),
                    "receiver_multiplier_qb_pair": receiver_multiplier_qb_pair,
                })
        if not scores or not field_scores:
            continue
        percentiles = [
            100 * (1 + sum(value > score for value in field_scores)) / len(field_scores)
            for score in scores
        ]
        record = {
            "platform": slate.platform.value,
            "format": slate.contest_format.value,
            "best_top_percent": min(percentiles),
            "average_top_percent": statistics.fmean(percentiles),
            "best_winner_gap": max(field_scores) - max(scores),
            "zero_rate": zero_slots / selected_slots if selected_slots else 0,
            "run_id": run["run_id"],
            "result": path.name,
            "field_size": len(field_scores),
            "player_errors": player_errors,
            "construction": {
                metric: _mean([item[metric] for item in construction])
                for metric in (
                    "salary_left", "average_ownership", "qb_stack", "bring_back",
                    "double_te", "low_owned", "receiver_multiplier_qb_pair",
                )
            },
        }
        prior = records_by_run.get(run["run_id"])
        if prior is None or record["field_size"] > prior["field_size"]:
            records_by_run[run["run_id"]] = record
    records = list(records_by_run.values())
    misses = defaultdict(list)
    for record in records:
        for player, error in record.pop("player_errors").items():
            misses[(record["platform"], record["format"], player)].append(error)
    return records, misses


def _fmt(value, metric: str) -> str:
    if value is None:
        return "—"
    if metric.endswith("_rate"):
        return f"{value:.0%}"
    return f"{value:.2f}"


def _projection_scorecard(contests, runs):
    groups = defaultdict(list)
    stage_groups = defaultdict(list)
    seen = set()
    for _, results, slate, _ in contests:
        ids = {player.platform_id for player in slate.players}
        eligible = [
            run for run in runs
            if run["slate"].platform == slate.platform
            and run["slate"].contest_format == slate.contest_format
            and {player.platform_id for player in run["slate"].players} == ids
        ]
        if not eligible:
            continue
        run = max(eligible, key=lambda item: item["created"])
        if run["path"] in seen:
            continue
        seen.add(run["path"])
        actuals = {
            _normalize(player.name): player.fantasy_points for player in results.players
        }
        selected = {player.platform_id for lineup in run["lineups"] for player, _ in lineup}
        for player in run["slate"].players:
            name = _normalize(player.name)
            if (
                player.platform_average is None or name not in actuals
                or name not in run["projections"]
                or (player.status or "").strip().upper() in {"O", "OUT", "IR", "INACTIVE"}
            ):
                continue
            actual = actuals[name]
            error = run["projections"][name] - actual
            p90 = run["p90"].get(name)
            row = (error, abs(player.platform_average - actual), None if p90 is None else actual > p90)
            prefix = (slate.platform.value, slate.contest_format.value)
            groups[(*prefix, "Full matched pool")].append(row)
            stages = run.get("stages", {})
            stage_pairs = (
                ("Pregame inputs after saved base", "saved_base", "before_current_roles"),
                ("Current roles", "before_current_roles", "after_current_roles"),
                ("Opportunity and confidence", "after_current_roles", "before_weekly_context"),
                ("Weekly context", "before_weekly_context", "after_weekly_context"),
                ("Final matchup and other changes", "after_weekly_context", "final"),
            )
            for label, before_stage, after_stage in stage_pairs:
                before = stages.get(before_stage, {}).get(player.platform_id)
                after = (
                    run["projections"][name] if after_stage == "final"
                    else stages.get(after_stage, {}).get(player.platform_id)
                )
                if before is None or after is None or abs(before - after) < 1e-9:
                    continue
                errors = (abs(before - actual), abs(after - actual))
                stage_groups[(*prefix, label, "Changed players")].append(errors)
                if player.platform_id in selected:
                    stage_groups[(*prefix, label, "Selected changed players")].append(errors)
            if player.platform_id in selected:
                groups[(*prefix, "Selected players")].append(row)
                groups[(*prefix, f"Selected {player.primary_position.value}")].append(row)
    lines = [
        "## Archived projection accuracy", "",
        "Latest matched archive per slate and platform. Player observations are pooled within each group. "
        "The salary-file average is scored on the same players. Positive bias means overprojection.", "",
        "| Platform · format | Group | Players | Model MAE | Salary average MAE | Bias | Above saved P90 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for (platform, fmt, group), rows in sorted(groups.items()):
        p90 = [exceeded for _, _, exceeded in rows if exceeded is not None]
        tail = f"{sum(p90)}/{len(p90)} ({statistics.fmean(p90):.1%})" if p90 else "—"
        lines.append(
            f"| {platform} · {fmt} | {group} | {len(rows)} | "
            f"{statistics.fmean(abs(error) for error, _, _ in rows):.2f} | "
            f"{statistics.fmean(baseline for _, baseline, _ in rows):.2f} | "
            f"{statistics.fmean(error for error, _, _ in rows):+.2f} | {tail} |"
        )
    lines.extend(("", "### Paired error by projection stage", ""))
    if not stage_groups:
        lines.append("No matched archives have usable stage snapshots with changed player projections.")
        return lines + [""]
    lines.extend((
        "Includes matched players whose median changed in each stage. Negative change means lower error.", "",
        "| Platform · format | Stage | Group | Players | Before MAE | After MAE | Change |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: |",
    ))
    for (platform, fmt, stage, group), rows in sorted(stage_groups.items()):
        before = statistics.fmean(row[0] for row in rows)
        after = statistics.fmean(row[1] for row in rows)
        lines.append(
            f"| {platform} · {fmt} | {stage} | {group} | {len(rows)} | "
            f"{before:.2f} | {after:.2f} | {after - before:+.2f} |"
        )
    return lines + [""]


def build_report(result_roots: tuple[Path, ...], salary_roots: tuple[Path, ...]) -> str:
    slates = _load_slates(_salary_files(salary_roots))
    grouped = defaultdict(list)
    matched_contests = []
    unmatched = []
    for path in _result_files(result_roots):
        try:
            matched = _match_slate(path, slates)
            if matched is None:
                unmatched.append(path.name)
                continue
            results, salary_path, slate, coverage = matched
            report = analyze_winner_strategies(path.read_bytes(), path.name, slate)
        except (OSError, ValueError, KeyError):
            unmatched.append(path.name)
            continue
        grouped[(slate.platform.value, slate.contest_format.value)].append(
            (path, salary_path, coverage, report)
        )
        matched_contests.append((path, results, slate, report))

    lines = ["# NFL season results audit", ""]
    matched_count = sum(len(items) for items in grouped.values())
    lines.extend((
        f"Matched **{matched_count}** independent NFL contests to salary slates.",
        f"Unmatched or unsupported files: **{len(unmatched)}**.",
        "All averages below weight each contest equally and collapse duplicate lineups within a contest.",
        "",
    ))
    for key in sorted(grouped):
        items = grouped[key]
        lines.extend((f"## {key[0]} · {key[1]}", ""))
        field_sizes = [item[3].field_size for item in items]
        lines.append(
            f"{len(items)} contests · median field {statistics.median(field_sizes):,.0f} "
            f"· range {min(field_sizes):,}–{max(field_sizes):,}."
        )
        lines.append("")
        lines.append("| Metric | Winner | Top 1% | Field | Top 1% − field | Direction consistency |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        importance = []
        for metric in METRICS:
            winner_values = []
            top_values = []
            field_values = []
            effects = []
            for _, _, _, report in items:
                bands = {band.label: band for band in report.bands}
                winner = getattr(bands.get("Winner"), metric, None)
                top = getattr(bands.get("Top 1%"), metric, None)
                field = getattr(bands.get("Field"), metric, None)
                winner_values.append(winner)
                top_values.append(top)
                field_values.append(field)
                if top is not None and field is not None:
                    effects.append(top - field)
            winner_mean = _mean(winner_values)
            top_mean = _mean(top_values)
            field_mean = _mean(field_values)
            effect = _mean(effects)
            if effect is None:
                continue
            positive = sum(value > 0 for value in effects)
            negative = sum(value < 0 for value in effects)
            consistency = max(positive, negative) / len(effects) if effects else 0
            direction = "+" if effect > 0 else ""
            lines.append(
                f"| {metric.replace('_', ' ')} | {_fmt(winner_mean, metric)} | "
                f"{_fmt(top_mean, metric)} | {_fmt(field_mean, metric)} | "
                f"{direction}{_fmt(effect, metric)} | {consistency:.0%} ({len(effects)} slates) |"
            )
            importance.append((consistency, abs(effect), metric, effect, len(effects)))
        lines.extend(("", "Most repeatable top-1% differences:", ""))
        for consistency, _, metric, effect, count in sorted(importance, reverse=True)[:5]:
            lines.append(
                f"- {metric.replace('_', ' ')}: {_fmt(effect, metric)} versus the field; "
                f"same direction in {consistency:.0%} of {count} usable contests."
            )
        lines.append("")

    runs = _load_runs(_run_files(result_roots))
    lines.extend(_projection_scorecard(matched_contests, runs))
    portfolio_records, misses = _portfolio_audit(matched_contests, runs)
    lines.extend(("## Generated portfolio performance", ""))
    if not portfolio_records:
        lines.append("No generated run packages could be matched reliably.")
    else:
        portfolio_groups = defaultdict(list)
        for record in portfolio_records:
            portfolio_groups[(record["platform"], record["format"])].append(record)
        lines.append(
            "These are reconstructed scores from saved run packages and final player outcomes. "
            "They include generated lineups even when they were not entered."
        )
        lines.append("")
        lines.append("| Format | Slates | Best lineup median finish | Portfolio average finish | Median gap to winner | Zero-score slot rate |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for key in sorted(portfolio_groups):
            records = portfolio_groups[key]
            lines.append(
                f"| {key[0]} · {key[1]} | {len(records)} | "
                f"top {statistics.median(item['best_top_percent'] for item in records):.1f}% | "
                f"top {statistics.median(item['average_top_percent'] for item in records):.1f}% | "
                f"{statistics.median(item['best_winner_gap'] for item in records):.2f} pts | "
                f"{statistics.fmean(item['zero_rate'] for item in records):.1%} |"
            )
        lines.extend(("", "Generated construction profile:", ""))
        lines.append("| Format | Salary left | Average ownership | QB stack | Bring-back | Double TE | Sub-5% players | Receiver multiplier + QB |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for key in sorted(portfolio_groups):
            records = portfolio_groups[key]
            value = lambda metric: _mean([
                item["construction"].get(metric) for item in records
            ])
            lines.append(
                f"| {key[0]} · {key[1]} | {value('salary_left'):.0f} | "
                f"{value('average_ownership'):.2f} | "
                f"{_fmt(value('qb_stack'), 'qb_stack_rate')} | "
                f"{_fmt(value('bring_back'), 'bring_back_rate')} | "
                f"{_fmt(value('double_te'), 'double_te_rate')} | "
                f"{value('low_owned'):.2f} | "
                f"{_fmt(value('receiver_multiplier_qb_pair'), 'receiver_multiplier_qb_pair_rate')} |"
            )
        recurring = []
        for (platform, contest_format, player), errors in misses.items():
            if len(errors) < 2:
                continue
            recurring.append((statistics.fmean(errors), len(errors), platform, contest_format, player))
        lines.extend(("", "Largest recurring overprojections among selected players:", ""))
        for bias, samples, platform, contest_format, player in sorted(recurring, reverse=True)[:12]:
            lines.append(
                f"- {player} ({platform} {contest_format}): +{bias:.2f} projected points "
                f"across {samples} independent saved slates."
            )
        lines.append("")
    if unmatched:
        lines.extend(("## Unmatched files", "", *[f"- {name}" for name in unmatched], ""))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--repo-backtests", type=Path, default=Path("data/backtests"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = build_report(
        (args.downloads, args.repo_backtests),
        (args.downloads, args.repo_backtests),
    )
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8")
    else:
        print(report)


if __name__ == "__main__":
    main()
