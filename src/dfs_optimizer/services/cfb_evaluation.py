from __future__ import annotations

import io
import json
import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from dfs_optimizer.backtesting import (
    ProjectionMetrics,
    evaluate_projections,
    import_contest_results_content,
)
from dfs_optimizer.models import Platform, Position
from dfs_optimizer.data_sources.cfb_usage import load_cfb_player_usage_snapshot

from .cfb_projections import (
    CFB_FORECAST_MODEL_VERSION,
    apply_cfb_game_lines,
    build_cfb_projections_from_file,
    infer_cfb_team_names_from_file,
    estimate_cfb_ownership,
    restore_verified_cfb_starters,
)
from .cfb_weekly_context import (
    apply_cfb_weekly_context,
    load_cfb_weekly_context_snapshot,
)
from .cfb_usage import apply_cfb_player_usage
from .confidence import apply_projection_confidence
from .opportunity import apply_opportunity_risk
from .ownership import apply_saved_ownership_calibration
from .projections import apply_uploaded_ownership
from .risk import (
    recommended_cfb_maximum_fragile_players,
    recommended_cfb_minimum_projection_ratio,
    suggest_default_excluded_player_ids,
    suggest_max_once_player_ids,
    suggest_player_exposure_limits,
)
from .role_adjustments import apply_current_role_adjustments
from .run_replay import (
    _contexts_from_settings,
    _read_lineups,
    _read_projections,
    _rebuild_lineups,
    replay_run_archive,
)
from .slates import load_uploaded_salary_file


@dataclass(frozen=True, slots=True)
class CFBLineupEvaluation:
    lineup_number: int
    score: float
    approximate_rank: int
    top_percent: float
    quarterbacks: int
    stacked_quarterbacks: int
    zero_point_players: tuple[str, ...]
    players: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CFBRunEvaluation:
    platform: Platform
    target_week: int
    archived_model_version: str | None
    current_model_version: str
    field_size: int
    winning_score: float
    original_lineups: tuple[CFBLineupEvaluation, ...]
    current_lineups: tuple[CFBLineupEvaluation, ...]
    original_projection_metrics: ProjectionMetrics
    current_projection_metrics: ProjectionMetrics

    @property
    def original_average_score(self) -> float:
        return _average(item.score for item in self.original_lineups)

    @property
    def current_average_score(self) -> float:
        return _average(item.score for item in self.current_lineups)

    @property
    def average_score_change(self) -> float:
        return self.current_average_score - self.original_average_score

    @property
    def best_score_change(self) -> float:
        return max(item.score for item in self.current_lineups) - max(
            item.score for item in self.original_lineups
        )


def evaluate_cfb_run_archive(
    run_content: bytes | str | Path,
    results_content: bytes,
    results_filename: str,
) -> CFBRunEvaluation:
    """Rebuild a saved CFB run with current logic and grade both portfolios."""
    payload = (
        Path(run_content).read_bytes()
        if isinstance(run_content, (str, Path)) else run_content
    )
    replay = replay_run_archive(payload)
    if not replay.integrity_ok:
        raise ValueError("run archive integrity verification failed")
    if not replay.reconstructable:
        raise ValueError(replay.reason or "this CFB run cannot be reconstructed")

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        settings = dict(manifest.get("settings", {}))
        salary_name = next(
            name for name in archive.namelist() if name.startswith("salary/")
        )
        history_name = next(
            name for name in archive.namelist()
            if name.startswith("inputs/cfb-") and "through-week" in name
        )
        salary_content = archive.read(salary_name)
        history_content = archive.read(history_name)
        archived_projections = _read_projections(archive.read("projections.csv"))
        archived_lineups = _read_lineups(
            archive.read("lineups.csv"), Platform(manifest["platform"])
        )
        lines_content = (
            archive.read("inputs/cfb-game-lines.csv")
            if "inputs/cfb-game-lines.csv" in archive.namelist() else None
        )
        weekly_content = (
            archive.read("inputs/cfb-weekly-context.json")
            if "inputs/cfb-weekly-context.json" in archive.namelist() else None
        )
        usage_content = (
            archive.read("inputs/cfb-player-usage.json")
            if "inputs/cfb-player-usage.json" in archive.namelist() else None
        )
        ownership_content = (
            archive.read("inputs/uploaded-ownership.csv")
            if "inputs/uploaded-ownership.csv" in archive.namelist() else None
        )

    slate = load_uploaded_salary_file(Path(salary_name).name, salary_content)
    target_week = int(settings["cfb_target_week"])
    with tempfile.TemporaryDirectory() as directory:
        history_path = Path(directory) / "cfb-history.csv"
        history_path.write_bytes(history_content)
        current_projections = build_cfb_projections_from_file(
            slate, history_path, target_week
        )
        team_names = infer_cfb_team_names_from_file(slate, history_path)
    if lines_content:
        current_projections, _ = apply_cfb_game_lines(
            slate, current_projections, lines_content
        )
    if weekly_content:
        weekly_context, _ = load_cfb_weekly_context_snapshot(weekly_content)
        current_projections, _ = apply_cfb_weekly_context(
            slate, current_projections, weekly_context
        )
    if usage_content:
        current_projections, _ = apply_cfb_player_usage(
            slate,
            current_projections,
            load_cfb_player_usage_snapshot(usage_content),
            team_names,
        )
    contexts = _contexts_from_settings(slate, settings)
    current_projections = restore_verified_cfb_starters(
        slate, current_projections, contexts
    )
    current_projections, _ = apply_current_role_adjustments(
        slate, current_projections, contexts
    )
    current_projections, opportunity = apply_opportunity_risk(
        slate, current_projections, contexts
    )
    if ownership_content:
        current_projections, _ = apply_uploaded_ownership(
            slate, current_projections, "uploaded-ownership.csv", ownership_content
        )
    else:
        current_projections = estimate_cfb_ownership(slate, current_projections)
        calibration = settings.get("ownership_calibration") or {}
        current_projections = apply_saved_ownership_calibration(
            slate,
            current_projections,
            calibration.get("position_adjustments", ()),
        )
    context_age = _context_age_minutes(manifest, settings)
    current_projections = apply_projection_confidence(
        slate,
        current_projections,
        contexts,
        context_age_minutes=context_age,
    )

    current_settings = _current_strategy_settings(
        slate, settings, current_projections, contexts, opportunity
    )
    current_lineups = _rebuild_lineups(
        slate, current_projections, current_settings
    )
    results = import_contest_results_content(results_content, results_filename)
    actuals = tuple(results.players)
    actual_by_name = {
        _normalize(item.name): item.fantasy_points for item in actuals
    }
    field_scores = tuple(
        item.points for item in results.scored_entries if item.points is not None
    )
    players_by_id = {item.platform_id: item for item in slate.players}
    original_players = tuple(
        tuple(players_by_id[player_id] for player_id in lineup_ids)
        for lineup_ids in archived_lineups
    )
    rebuilt_players = tuple(
        tuple(entry.player for entry in lineup.entries)
        for lineup in current_lineups
    )
    return CFBRunEvaluation(
        platform=slate.platform,
        target_week=target_week,
        archived_model_version=settings.get("projection_model_version"),
        current_model_version=CFB_FORECAST_MODEL_VERSION,
        field_size=len(results.entries),
        winning_score=max(field_scores),
        original_lineups=_score_lineups(
            original_players, actual_by_name, field_scores
        ),
        current_lineups=_score_lineups(
            rebuilt_players, actual_by_name, field_scores
        ),
        original_projection_metrics=evaluate_projections(
            archived_projections, actuals
        ),
        current_projection_metrics=evaluate_projections(
            current_projections, actuals
        ),
    )


def _current_strategy_settings(
    slate, settings, projections, contexts, opportunity
) -> dict:
    output = dict(settings)
    players = {item.platform_id: item for item in slate.players}
    names = {player_id: player.name for player_id, player in players.items()}
    current_excluded = suggest_default_excluded_player_ids(
        slate, projections, contexts
    )
    archived_excluded = set(settings.get("excluded_players", ()))
    output["excluded_players"] = tuple(sorted(
        archived_excluded | {names[item] for item in current_excluded if item in names}
    ))
    risk_ids = suggest_max_once_player_ids(slate, projections, contexts) | frozenset(
        item.platform_id
        for item in opportunity
        if item.tier == "Fragile"
        and players.get(item.platform_id) is not None
        and players[item.platform_id].primary_position == Position.QB
    )
    output["cfb_fragile_players"] = tuple(sorted(
        names[item] for item in risk_ids if item in names
    ))
    output["maximum_fragile_players_per_lineup"] = (
        recommended_cfb_maximum_fragile_players(slate.platform)
    )
    output["minimum_fragile_player_ceiling"] = (
        8 if slate.platform == Platform.FANDUEL else 6
    )
    supported_same_team_running_backs = frozenset(
        item.platform_id
        for item in opportunity
        if item.tier in {"Strong", "Usable"}
        and players.get(item.platform_id) is not None
        and players[item.platform_id].primary_position == Position.RB
    )
    output["avoid_unsupported_same_team_running_backs"] = True
    output["supported_same_team_running_backs"] = tuple(sorted(
        names[player_id]
        for player_id in supported_same_team_running_backs
        if player_id in names
    ))
    limits = suggest_player_exposure_limits(
        slate, projections, contexts, opportunity
    )
    output["automatic_player_exposure_limits"] = tuple(
        {
            "player": names[player_id],
            "maximum_exposure": limit,
        }
        for player_id, limit in limits.items() if player_id in names
    )
    output["minimum_quarterbacks"] = 2
    output["stack_each_quarterback"] = slate.platform != Platform.FANDUEL
    output["minimum_projection_ratio"] = recommended_cfb_minimum_projection_ratio(
        slate.platform, int(settings.get("lineups") or 1)
    )
    return output


def _score_lineups(lineups, actual_by_name, field_scores):
    output = []
    for number, lineup in enumerate(lineups, 1):
        names = tuple(item.name for item in lineup)
        score = sum(actual_by_name.get(_normalize(name), 0.0) for name in names)
        quarterbacks = tuple(
            item for item in lineup if item.primary_position == Position.QB
        )
        stacked = sum(
            any(
                teammate.team == quarterback.team
                and teammate.primary_position in {Position.WR, Position.TE}
                for teammate in lineup
            )
            for quarterback in quarterbacks
        )
        rank = 1 + sum(value > score for value in field_scores)
        output.append(CFBLineupEvaluation(
            lineup_number=number,
            score=score,
            approximate_rank=rank,
            top_percent=100 * rank / len(field_scores),
            quarterbacks=len(quarterbacks),
            stacked_quarterbacks=stacked,
            zero_point_players=tuple(
                name for name in names
                if actual_by_name.get(_normalize(name), 0.0) == 0
            ),
            players=names,
        ))
    return tuple(output)


def _context_age_minutes(manifest, settings) -> float | None:
    checked_at = settings.get("player_context_checked_at")
    created_at = manifest.get("created_at_utc")
    if not checked_at or not created_at:
        return None
    return max(0.0, (
        datetime.fromisoformat(created_at) - datetime.fromisoformat(checked_at)
    ).total_seconds() / 60)


def _normalize(value: str) -> str:
    return "".join(
        character for character in re.sub(
            r"\s+\([^()]+\)\s*$", "", value
        ).casefold() if character.isalnum()
    )


def _average(values) -> float:
    values = tuple(values)
    return sum(values) / len(values)
