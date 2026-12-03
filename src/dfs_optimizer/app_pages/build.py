from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import asdict, replace
from datetime import datetime, timezone
from uuid import uuid4

import pandas as pd
import streamlit as st

from dfs_optimizer.app_ui import (
    apply_platform_theme,
    compact_file_uploader,
    hero,
    loading_state,
    optional_label,
    page_kicker,
    section_intro,
    summary_strip,
)
from dfs_optimizer.importers import match_projections
from dfs_optimizer.models import ContestFormat, Platform, Position, Sport
from dfs_optimizer.optimization import (
    ClassicOptimizationSettings,
    LineupOptimizationError,
    SingleGameOptimizationSettings,
    generate_classic_3max_portfolio,
    generate_classic_lineups,
    generate_single_game_3max_portfolio,
    generate_single_game_lineups,
)
try:
    from dfs_optimizer.optimization.single_game import (
        DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES,
        DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM,
    )
except ImportError:
    # Streamlit can retain the earlier single-game module while hot-reloading
    # this page after a deployment adds a new exported default.
    from importlib import reload
    from dfs_optimizer.optimization import single_game as _single_game

    _single_game = reload(_single_game)
    DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES = (
        _single_game.DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES
    )
    DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM = (
        _single_game.DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM
    )
from dfs_optimizer.services.projections import (
    apply_uploaded_ownership,
    apply_uploaded_projection_consensus,
    recent_nfl_receiver_targets,
)
from dfs_optimizer.services.ownership import (
    NFL_CLASSIC_OWNERSHIP_MODEL_VERSION,
    NFL_SHOWDOWN_OWNERSHIP_MODEL_VERSION,
    OWNERSHIP_CALIBRATION_VERSION,
    calibrate_estimated_ownership,
    estimate_nfl_ownership,
)
from dfs_optimizer.services.calibration import list_calibration_records
from dfs_optimizer.services.duplication import DUPLICATION_MODEL_VERSION
from dfs_optimizer.services.opportunity import apply_opportunity_risk
from dfs_optimizer.services.defensive_matchups import (
    apply_receiver_matchup_context,
    build_cornerback_profiles,
    defensive_matchup_snapshot,
)
try:
    from dfs_optimizer.services.props import apply_nfl_prop_projection_signals
except ImportError:
    # A running Streamlit process may still hold the module version from
    # before projection-aware prop signals were added.
    from importlib import reload
    from dfs_optimizer.services import props as _props

    _props = reload(_props)
    apply_nfl_prop_projection_signals = _props.apply_nfl_prop_projection_signals
from dfs_optimizer.data_sources.nfl_props import (
    NFL_TEAM_NAMES,
    PROP_MARKETS,
    fetch_nfl_prop_consensus,
)
from dfs_optimizer.data_sources.nfl_news import (
    fetch_nfl_news_candidates,
    nfl_news_snapshot,
)
from dfs_optimizer.data_sources.nfl_wr_cb_matchups import load_wr_cb_matchups
try:
    from dfs_optimizer.services.role_adjustments import (
        ROLE_ADJUSTMENT_MODEL_VERSION_V3 as ROLE_ADJUSTMENT_MODEL_VERSION,
        apply_current_role_adjustments,
    )
except ImportError:
    # Streamlit can retain the previous service module across a source edit.
    # The versioned import forces the live process onto the updated logic.
    from importlib import reload
    from dfs_optimizer.services import role_adjustments as _role_adjustments

    _role_adjustments = reload(_role_adjustments)
    ROLE_ADJUSTMENT_MODEL_VERSION = (
        _role_adjustments.ROLE_ADJUSTMENT_MODEL_VERSION_V3
    )
    apply_current_role_adjustments = (
        _role_adjustments.apply_current_role_adjustments
    )
from dfs_optimizer.services.player_context import (
    PlayerContext,
    apply_final_status_overrides,
    final_status_csv_template,
    fetch_player_context,
    import_final_status_csv,
    import_player_context_csv,
    player_context_csv_template,
    player_context_snapshot,
    summarize_prelock_context,
    started_game_player_ids,
    verified_player_context_ids,
)
try:
    from dfs_optimizer.services.player_context import refresh_final_nfl_status_context
except ImportError:
    # Streamlit may retain an imported service module across a source update.
    # Reload once so adding the live final-status helper does not require a
    # broken intermediate page load.
    from importlib import reload
    from dfs_optimizer.services import player_context as _player_context

    _player_context = reload(_player_context)
    refresh_final_nfl_status_context = (
        _player_context.refresh_final_nfl_status_context
    )
try:
    from dfs_optimizer.services.risk import (
        recommended_cfb_maximum_fragile_players,
        recommended_cfb_minimum_projection_ratio,
        suggest_default_excluded_player_ids,
        suggest_max_once_player_ids,
        suggest_nfl_classic_downside_player_ids,
        suggest_player_exposure_limits,
        suggest_secondary_role_player_ids,
        trusted_showdown_core_ids,
    )
except ImportError:
    # Streamlit can rerun a changed page while retaining an older imported
    # service module. Reload once so newly added helpers are available without
    # requiring the user to repair the session manually.
    from importlib import reload
    from dfs_optimizer.services import risk as _risk

    _risk = reload(_risk)
    recommended_cfb_maximum_fragile_players = _risk.recommended_cfb_maximum_fragile_players
    recommended_cfb_minimum_projection_ratio = _risk.recommended_cfb_minimum_projection_ratio
    suggest_default_excluded_player_ids = _risk.suggest_default_excluded_player_ids
    suggest_max_once_player_ids = _risk.suggest_max_once_player_ids
    suggest_nfl_classic_downside_player_ids = (
        _risk.suggest_nfl_classic_downside_player_ids
    )
    suggest_player_exposure_limits = _risk.suggest_player_exposure_limits
    suggest_secondary_role_player_ids = _risk.suggest_secondary_role_player_ids
    trusted_showdown_core_ids = _risk.trusted_showdown_core_ids
from dfs_optimizer.services.cfb_projections import (
    CFB_FORECAST_MODEL_VERSION,
    CFB_OWNERSHIP_MODEL_VERSION,
    estimate_cfb_ownership,
    historically_verified_cfb_player_ids,
    restore_verified_cfb_starters,
)
from dfs_optimizer.services.confidence import apply_projection_confidence
from dfs_optimizer.services.weekly_context import (
    apply_coach_signals_to_player_context,
    apply_inferred_news_signals_to_player_context,
    apply_live_weather,
    append_weekly_snapshot_history,
    build_weekly_context,
    coach_signal_csv_template,
    import_coach_signals,
    infer_high_confidence_news_signals,
    infer_roster_competition_signals,
    load_practice_trajectories,
    supports_showdown_special_teams_scenario,
    weekly_context_snapshot,
)
from dfs_optimizer.services.weekly_adjustments import apply_weekly_projection_context
from dfs_optimizer.services import scenarios as _scenarios

if "script_type" not in getattr(
    _scenarios.LineupScenarioAnalysis, "__dataclass_fields__", {}
):
    # Discard the pre-game-script schema retained by a running Streamlit
    # process before creating or serializing any scenario objects.
    from importlib import reload

    _scenarios = reload(_scenarios)
simulate_lineups = _scenarios.simulate_lineups
FINAL_REVIEW_SIMULATIONS = _scenarios.FINAL_REVIEW_SIMULATIONS
PORTFOLIO_SELECTION_SIMULATIONS = _scenarios.PORTFOLIO_SELECTION_SIMULATIONS
try:
    from dfs_optimizer.services.run_archive import build_run_archive, save_run_archive
except ImportError:
    # Streamlit Cloud can retain an already-imported module across a Git pull.
    # Reload once so a page update and its service module cannot get out of sync.
    from importlib import reload
    from dfs_optimizer.services import run_archive as _run_archive

    _run_archive = reload(_run_archive)
    build_run_archive = _run_archive.build_run_archive
    save_run_archive = _run_archive.save_run_archive


@st.cache_data(ttl=15 * 60, max_entries=8, show_spinner=False)
def _current_nfl_news(slate):
    return fetch_nfl_news_candidates(slate)


@st.cache_data(ttl=30 * 60, max_entries=16, show_spinner=False)
def _current_nfl_props(api_key: str, teams: tuple[str, ...]):
    return fetch_nfl_prop_consensus(api_key, teams=frozenset(teams))


def _odds_api_key() -> str:
    key = os.environ.get("THE_ODDS_API_KEY", "")
    if key:
        return key
    try:
        return str(st.secrets.get("THE_ODDS_API_KEY", ""))
    except (FileNotFoundError, KeyError):
        return ""


slate = st.session_state.get("slate")
projections = st.session_state.get("projections", ())
if slate is not None:
    apply_platform_theme(slate.platform)
page_kicker(2, "Build")
hero(
    "Make the final calls.",
    "Review the few decisions that need you, then generate your portfolio.",
    compact=True,
)
if slate is None or not projections:
    st.warning("Build projections on the Slate & projections screen first.", icon=":material/arrow_back:")
    st.stop()

build_loading_slot = st.empty()


def context_age_minutes() -> float | None:
    checked_at = st.session_state.get("player_context_built_at")
    if checked_at is None:
        return None
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - checked_at).total_seconds() / 60)


def attempt_age_minutes(key: str) -> float | None:
    attempted_at = st.session_state.get(key)
    if attempted_at is None:
        return None
    if attempted_at.tzinfo is None:
        attempted_at = attempted_at.replace(tzinfo=timezone.utc)
    return max(
        0.0,
        (datetime.now(timezone.utc) - attempted_at).total_seconds() / 60,
    )


def _merge_automatic_context(items) -> tuple[PlayerContext, ...]:
    """Preserve manual workload reports and final statuses during auto-refresh."""
    refreshed = tuple(items)
    saved_reports = {
        item.platform_id: item
        for item in st.session_state.get("player_context", ())
        if item.expected_role
    }
    refreshed = tuple(
        replace(
            item,
            expected_role=saved_reports[item.platform_id].expected_role,
            role_note=saved_reports[item.platform_id].role_note,
        )
        if item.platform_id in saved_reports else item
        for item in refreshed
    )
    refreshed_ids = {item.platform_id for item in refreshed}
    refreshed += tuple(
        item for player_id, item in saved_reports.items()
        if player_id not in refreshed_ids
    )
    return apply_final_status_overrides(
        refreshed, tuple(st.session_state.get("final_status_context", ()))
    )


# Live inputs are part of loading a slate, not a separate user task. Refresh
# once per slate and then every 30 minutes while the Build page remains open.
if slate.sport == Sport.NFL:
    automatic_key = (hash(slate), slate.contest_format.value)
    previous_context_key = st.session_state.get("automatic_context_key")
    if previous_context_key != automatic_key:
        # Keep restored/manual context only when it belongs to this salary file.
        # Never let context from a prior slate survive a failed network refresh.
        slate_player_ids = {player.platform_id for player in slate.players}
        st.session_state["player_context"] = tuple(
            item for item in st.session_state.get("player_context", ())
            if item.platform_id in slate_player_ids
        )
    if st.session_state.get("automatic_news_key") != automatic_key:
        st.session_state["nfl_news_candidates"] = ()
        st.session_state["automatic_news_role_signals"] = ()
        st.session_state.pop("nfl_news_snapshot", None)
        st.session_state.pop("nfl_news_checked_at", None)
    if (
        slate.contest_format != ContestFormat.SINGLE_GAME
        or st.session_state.get("automatic_props_key") != automatic_key
    ):
        # Prop lines are event-specific. In particular, Showdown props must not
        # be applied after the user switches to a Classic slate.
        st.session_state["nfl_prop_consensus"] = ()
        st.session_state.pop("nfl_prop_checked_at", None)
        st.session_state.pop("nfl_prop_credits_remaining", None)

    context_attempt_age = attempt_age_minutes("player_context_last_attempted_at")
    context_needs_refresh = (
        st.session_state.get("automatic_context_key") != automatic_key
        or context_attempt_age is None
        or context_attempt_age > 30
    )
    if context_needs_refresh:
        loading_state(
            build_loading_slot,
            "Refreshing slate intelligence",
            "Checking injuries, depth charts, and active roles.",
            step=1,
            total_steps=4,
        )
        st.session_state["automatic_context_key"] = automatic_key
        st.session_state["player_context_last_attempted_at"] = datetime.now(timezone.utc)
        st.session_state["player_context_attempted"] = True
        try:
            refreshed_context = _merge_automatic_context(
                fetch_player_context(slate, "data/cache", refresh=True)
            )
            st.session_state["player_context"] = refreshed_context
            st.session_state["player_context_source"] = (
                "Sleeper + nflverse depth and injury data"
                + (
                    " + uploaded final active/inactive report"
                    if st.session_state.get("final_status_context") else ""
                )
            )
            st.session_state["player_context_error"] = None
            st.session_state["player_context_built_at"] = datetime.now(timezone.utc)
            data_health = st.session_state.get("historical_data_health", {})
            season_value = data_health.get("season")
            week_value = data_health.get("target_week")
            if season_value and week_value:
                checked_at = datetime.now(timezone.utc)
                refreshed_weekly_context = apply_live_weather(
                    build_weekly_context(
                        slate, season_value, week_value, "data/cache"
                    )
                )
                refreshed_snapshot = weekly_context_snapshot(
                    refreshed_weekly_context,
                    season=season_value,
                    week=week_value,
                    checked_at=checked_at,
                    coach_signals=tuple(st.session_state.get("coach_signals", ())),
                    slate=slate,
                    player_context=refreshed_context,
                )
                st.session_state["weekly_context"] = refreshed_weekly_context
                st.session_state["weekly_context_checked_at"] = checked_at
                st.session_state["weekly_context_snapshot"] = refreshed_snapshot
                append_weekly_snapshot_history(
                    f"data/cache/weekly_context/{season_value}-week-{week_value}.jsonl",
                    refreshed_snapshot,
                )
        except (OSError, ValueError) as exc:
            st.session_state["player_context_error"] = str(exc)

    news_attempt_age = attempt_age_minutes("nfl_news_last_attempted_at")
    if (
        st.session_state.get("automatic_news_key") != automatic_key
        or news_attempt_age is None
        or news_attempt_age > 15
    ):
        loading_state(
            build_loading_slot,
            "Reading current team news",
            "Applying confirmed role changes and roster competition.",
            step=2,
            total_steps=4,
        )
        st.session_state["automatic_news_key"] = automatic_key
        st.session_state["nfl_news_last_attempted_at"] = datetime.now(timezone.utc)
        try:
            news_candidates = _current_nfl_news(slate)
            st.session_state["nfl_news_candidates"] = news_candidates
            automatic_news_signals = infer_high_confidence_news_signals(
                news_candidates
            )
            automatic_news_signals = (
                *automatic_news_signals,
                *infer_roster_competition_signals(
                    slate,
                    news_candidates,
                    tuple(st.session_state.get("player_context", ())),
                ),
            )
            st.session_state["automatic_news_role_signals"] = (
                automatic_news_signals
            )
            st.session_state["player_context"] = (
                apply_inferred_news_signals_to_player_context(
                    slate,
                    tuple(st.session_state.get("player_context", ())),
                    automatic_news_signals,
                )
            )
            st.session_state["nfl_news_checked_at"] = datetime.now(timezone.utc)
            st.session_state["nfl_news_snapshot"] = nfl_news_snapshot(news_candidates)
            st.session_state["nfl_news_error"] = None
            data_health = st.session_state.get("historical_data_health", {})
            season_value = data_health.get("season")
            week_value = data_health.get("target_week")
            if season_value and week_value and st.session_state.get("weekly_context"):
                st.session_state["weekly_context_snapshot"] = weekly_context_snapshot(
                    tuple(st.session_state["weekly_context"]),
                    season=season_value,
                    week=week_value,
                    checked_at=st.session_state.get("weekly_context_checked_at"),
                    coach_signals=(
                        tuple(st.session_state.get("coach_signals", ()))
                        + automatic_news_signals
                    ),
                    slate=slate,
                    player_context=tuple(st.session_state["player_context"]),
                )
        except (OSError, ValueError) as exc:
            st.session_state["nfl_news_error"] = str(exc)

    odds_key = _odds_api_key()
    if slate.contest_format == ContestFormat.SINGLE_GAME and odds_key:
        prop_attempt_age = attempt_age_minutes("nfl_props_last_attempted_at")
        if (
            st.session_state.get("automatic_props_key") != automatic_key
            or prop_attempt_age is None
            or prop_attempt_age > 30
        ):
            loading_state(
                build_loading_slot,
                "Matching betting context",
                "Cross-checking player markets for this Showdown slate.",
                step=3,
                total_steps=4,
            )
            st.session_state["automatic_props_key"] = automatic_key
            st.session_state["nfl_props_last_attempted_at"] = datetime.now(timezone.utc)
            try:
                teams = tuple(sorted(
                    NFL_TEAM_NAMES[team]
                    for team in slate.teams
                    if team in NFL_TEAM_NAMES
                ))
                props, remaining = _current_nfl_props(odds_key, teams)
                st.session_state["nfl_prop_consensus"] = props
                st.session_state["nfl_prop_checked_at"] = datetime.now(timezone.utc)
                st.session_state["nfl_prop_credits_remaining"] = remaining
                st.session_state["nfl_props_error"] = None
            except (OSError, ValueError) as exc:
                st.session_state["nfl_props_error"] = str(exc)

player_context = tuple(st.session_state.get("player_context", ()))
canonical_base_projections = (
    tuple(st.session_state.get("base_projections", ())) or tuple(projections)
)
base_projections = restore_verified_cfb_starters(
    slate, canonical_base_projections, player_context
)
prop_matches = 0
prop_adjustments = ()
if slate.sport == Sport.NFL and st.session_state.get("nfl_prop_consensus"):
    base_projections, prop_matches, prop_adjustments = apply_nfl_prop_projection_signals(
        slate,
        base_projections,
        tuple(st.session_state["nfl_prop_consensus"]),
    )
projections, role_adjustments = apply_current_role_adjustments(
    slate, base_projections, player_context
)
weekly_context = tuple(st.session_state.get("weekly_context", ()))
health = st.session_state.get("historical_data_health", {})
practice_trajectories = ()
if health.get("season") and health.get("target_week"):
    practice_trajectories = load_practice_trajectories(
        f"data/cache/weekly_context/{health['season']}-week-{health['target_week']}.jsonl"
    )
projections, weekly_adjustments = apply_weekly_projection_context(
    slate, projections, weekly_context, practice_trajectories
)
if slate.sport == Sport.CFB:
    weekly_adjustments = tuple(
        st.session_state.get("cfb_weekly_adjustments", ())
    )
defensive_profiles = ()
defensive_matchup_adjustments = ()
wr_cb_matchups = ()
if slate.sport == Sport.NFL and health.get("season") and health.get("target_week"):
    loading_state(
        build_loading_slot,
        "Finalizing matchup context",
        "Evaluating opportunity, ownership, weather, and receiver matchups.",
        step=4,
        total_steps=4,
    )
    defensive_profiles = build_cornerback_profiles(
        slate,
        "data/cache",
        season=int(health["season"]),
        week=int(health["target_week"]),
    )
    try:
        wr_cb_matchups = load_wr_cb_matchups(
            int(health["season"]), "data/cache", max_age_hours=6, timeout=3
        )
    except (ImportError, OSError, ValueError, json.JSONDecodeError):
        wr_cb_matchups = ()
    projections, defensive_matchup_adjustments = apply_receiver_matchup_context(
        slate, tuple(projections), defensive_profiles, player_context, wr_cb_matchups
    )
projections, opportunity_assessments = apply_opportunity_risk(
    slate, projections, player_context
)
if slate.sport == Sport.CFB and not st.session_state.get("ownership_hash"):
    projections = estimate_cfb_ownership(slate, projections)
else:
    projections = estimate_nfl_ownership(slate, projections)
ownership_calibration = None
if slate.sport in {Sport.NFL, Sport.CFB} and not st.session_state.get("ownership_hash"):
    projections, ownership_calibration = calibrate_estimated_ownership(
        slate, projections, list_calibration_records()
    )
projections = apply_projection_confidence(
    slate, projections, player_context,
    context_age_minutes=context_age_minutes(),
)
st.session_state["projections"] = projections
st.session_state["role_adjustments"] = role_adjustments
st.session_state["opportunity_assessments"] = opportunity_assessments
st.session_state["weekly_projection_adjustments"] = weekly_adjustments
st.session_state["defensive_matchup_profiles"] = defensive_profiles
st.session_state["defensive_matchup_adjustments"] = defensive_matchup_adjustments
st.session_state["wr_cb_matchups"] = wr_cb_matchups
build_loading_slot.empty()
projection_by_id = {item.platform_id: item for item in projections}
role_adjustment_by_id = {item.platform_id: item for item in role_adjustments}
opportunity_by_id = {item.platform_id: item for item in opportunity_assessments}
context_by_id = {item.platform_id: item for item in player_context}
cfb_game_environments = st.session_state.get("cfb_game_environments", {})
default_unique = 3 if slate.contest_format == ContestFormat.CLASSIC else 2
players = {p.platform_id: p for p in slate.players if p.platform_id in projection_by_id}
suggested_max_once = suggest_max_once_player_ids(
    slate, tuple(projections), player_context
) & players.keys()
suggested_exposure_limits = suggest_player_exposure_limits(
    slate, tuple(projections), player_context, opportunity_assessments
)
if slate.sport == Sport.CFB and slate.contest_format == ContestFormat.CLASSIC:
    # CFB volatility should scale with portfolio size instead of turning every
    # risk flag into the same hard one-lineup constraint.
    suggested_max_once = frozenset()
elif slate.sport == Sport.NFL and slate.contest_format == ContestFormat.SINGLE_GAME:
    # The normal 67% Showdown exposure cap already limits every non-core player
    # to two of three lineups. Automatically stacking one-lineup caps on several
    # viable receivers and backs can make FanDuel's six-slot portfolio
    # needlessly infeasible. Keep Max once available as an explicit expert
    # choice, but do not preselect it for Showdown.
    suggested_max_once = frozenset()
suggested_excluded = (
    suggest_default_excluded_player_ids(slate, tuple(projections), player_context)
    & players.keys()
)
label = lambda pid: f"{players[pid].name} — {players[pid].team} {players[pid].primary_position.value}"


def store_player_context(
    items, source: str = "Sleeper + nflverse depth and injury data"
) -> None:
    st.session_state["player_context"] = tuple(items)
    st.session_state["player_context_source"] = source
    st.session_state["player_context_error"] = None
    st.session_state["player_context_built_at"] = datetime.now(timezone.utc)
    st.session_state["player_context_attempted"] = True


def store_role_report(player_id: str, expected_role: str | None, note: str) -> None:
    """Merge an auditable pre-lock workload report into live player context."""
    contexts = {
        item.platform_id: item
        for item in st.session_state.get("player_context", ())
    }
    current = contexts.get(player_id) or PlayerContext(
        player_id, None, None, None, None
    )
    contexts[player_id] = replace(
        current,
        expected_role=expected_role,
        role_note=note.strip() or None,
    )
    # Do not call ``store_player_context`` here: a manual report must not make
    # an older automated injury/depth snapshot appear freshly downloaded.
    st.session_state["player_context"] = tuple(contexts.values())
    st.session_state["player_context_error"] = None
    st.session_state["player_context_attempted"] = True


def merge_refreshed_player_context(items) -> tuple[PlayerContext, ...]:
    """Keep human-confirmed workload and final-status facts across refreshes."""
    refreshed = tuple(items)
    saved_reports = {
        item.platform_id: item
        for item in st.session_state.get("player_context", ())
        if item.expected_role
    }
    refreshed = tuple(
        replace(
            item,
            expected_role=saved_reports[item.platform_id].expected_role,
            role_note=saved_reports[item.platform_id].role_note,
        )
        if item.platform_id in saved_reports else item
        for item in refreshed
    )
    refreshed_ids = {item.platform_id for item in refreshed}
    refreshed += tuple(
        item for player_id, item in saved_reports.items()
        if player_id not in refreshed_ids
    )
    return apply_final_status_overrides(
        refreshed, tuple(st.session_state.get("final_status_context", ()))
    )


def add_generation_warning(existing: str | None, message: str) -> str:
    """Preserve every material fallback instead of hiding an earlier warning."""
    return f"{existing} {message}" if existing else message


def normalized_display_name(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


prelock = summarize_prelock_context(slate, player_context)
cfb_context_confirmed = True
cfb_acknowledged_ids = frozenset()
cfb_pending_key = f"cfb-unverified-selected-{hash(slate)}"
attention_ids = (
    prelock.questionable_player_ids
    | prelock.unavailable_player_ids
    | prelock.backup_quarterback_ids
    | prelock.subordinate_skill_player_ids
)
actionable_attention_ids = (
    (attention_ids & players.keys())
    - prelock.unavailable_player_ids
    - suggested_excluded
    - started_game_player_ids(slate)
)
automatic_change_rows = []
for item in role_adjustments:
    if abs(item.factor - 1) >= .001:
        automatic_change_rows.append({
            "Player": item.player,
            "Signal": "Current role",
            "Impact": f"{(item.factor - 1):+.0%}",
            "Why": item.reason,
        })
for item in weekly_adjustments:
    automatic_change_rows.append({
        "Player": item.player,
        "Signal": "Weather",
        "Impact": f"{(item.factor - 1):+.0%}",
        "Why": " · ".join(item.reasons),
    })
for item in prop_adjustments:
    factor = (
        item.adjusted_projection / item.original_projection
        if item.original_projection else 1
    )
    automatic_change_rows.append({
        "Player": item.player,
        "Signal": "Betting markets",
        "Impact": (
            "Ceiling ↑"
            if abs(factor - 1) < .001
            else f"{(factor - 1):+.0%}"
        ),
        "Why": f"{len(item.markets)} volume/yardage markets matched",
    })
for item in defensive_matchup_adjustments:
    if abs(item.median_multiplier - 1) >= .001:
        automatic_change_rows.append({
            "Player": item.player,
            "Signal": "Secondary matchup",
            "Impact": f"{(item.median_multiplier - 1):+.0%}",
            "Why": item.reason,
        })

slate_receiver_keys = {
    (player.team, normalized_display_name(player.name))
    for player in players.values()
    if player.primary_position == Position.WR
}
slate_wr_cb_matchups = tuple(
    item for item in wr_cb_matchups
    if (item.receiver_team, normalized_display_name(item.receiver))
    in slate_receiver_keys
)
if slate.sport == Sport.NFL:
    ready_sources = sum((
        bool(player_context),
        bool(weekly_context),
        bool(st.session_state.get("nfl_news_candidates")),
        bool(prop_matches),
        bool(slate_wr_cb_matchups),
        bool(projections),
    ))
    included_context = (
        "injuries and depth · recent opportunity · news and coach roles · "
        "rest and travel · weather · betting context · ownership · "
        "receiver/secondary matchups"
    )
else:
    ready_sources = sum((
        bool(player_context),
        bool(projections),
        bool(cfb_game_environments),
    ))
    included_context = (
        "current depth roles · recent usage · game totals and spreads · "
        "kickoff weather · availability · ownership · projection confidence"
    )
shadow_matchups = tuple(
    item for item in slate_wr_cb_matchups if item.projected_shadow
)

summary_strip(
    (
        "Slate has started"
        if prelock.started_games and len(prelock.started_games) == prelock.total_games
        else "Ready to build"
        if not actionable_attention_ids
        else f"Review {len(actionable_attention_ids)} player{'s' if len(actionable_attention_ids) != 1 else ''}"
    ),
    (
        f"{len(automatic_change_rows)} automatic projection changes · "
        f"{len(shadow_matchups)} projected shadow matchup"
        f"{'s' if len(shadow_matchups) != 1 else ''} · "
        f"{len(prelock.unavailable_player_ids)} unavailable"
    ),
)

if prelock.started_games:
    st.warning(
        f"{len(prelock.started_games)} game(s) have started. Players from "
        "those games are excluded from new lineups.",
        icon=":material/lock_clock:",
    )

with st.expander(
    f"Model inputs applied · {ready_sources} feeds · "
    f"{len(automatic_change_rows)} changes",
    icon=":material/neurology:",
):
    section_intro(
        "Slate intelligence",
        "The app has already applied the usable signals. Review the exceptions; you do not need to translate the raw data yourself.",
        icon=":material/neurology:",
    )
    st.markdown(
        f":green-badge[{ready_sources} feeds ready] "
        f":blue-badge[{len(automatic_change_rows)} model changes] "
        + (
            f":orange-badge[{len(actionable_attention_ids)} need review]"
            if actionable_attention_ids else ":green-badge[No required player decisions]"
        )
    )
    st.caption(
        f"Included automatically · {included_context}"
    )
    if automatic_change_rows:
        with st.expander(
            f"See {len(automatic_change_rows)} automatic projection changes",
            icon=":material/auto_awesome:",
        ):
            st.dataframe(
                pd.DataFrame(automatic_change_rows),
                hide_index=True,
                width="stretch",
                column_config={
                    "Player": st.column_config.TextColumn(pinned=True),
                    "Impact": st.column_config.TextColumn(width="small"),
                    "Why": st.column_config.TextColumn(width="large"),
                },
            )
    if slate_wr_cb_matchups:
        with st.expander(
            f"Receiver matchups · {len(slate_wr_cb_matchups)} players",
            icon=":material/compare_arrows:",
        ):
            if shadow_matchups:
                st.info(
                    "Projected shadow · " + " · ".join(
                        f"{item.defender} → {item.receiver}"
                        for item in shadow_matchups
                    ),
                    icon=":material/person_pin_circle:",
                )
            st.caption(
                "Shadow labels are ESPN pregame projections, not confirmed assignments. "
                "Alignment percentages show where each player has actually lined up."
            )
            st.dataframe(
                pd.DataFrame([{
                    "Receiver": item.receiver,
                    "Team": item.receiver_team,
                    "Primary WR spot": item.receiver_position,
                    "Defender": item.defender,
                    "Primary CB spot": item.defender_position,
                    "Shadow": "Projected" if item.projected_shadow else "No",
                    "Zone %": item.zone_pct,
                    "Matchup": item.matchup_fantasy_rate_delta,
                } for item in slate_wr_cb_matchups]),
                hide_index=True,
                width="stretch",
                column_config={
                    "Receiver": st.column_config.TextColumn(pinned=True),
                    "Zone %": st.column_config.NumberColumn(format="%d%%"),
                    "Matchup": st.column_config.NumberColumn(
                        format="%+.2f",
                        help="ESPN matchup fantasy-points-per-route differential. Positive favors the receiver.",
                    ),
                },
            )

show_optional_tools = st.toggle(
    "Review data sources or make a manual override",
    value=False,
    key=f"build-optional-tools-{hash(slate)}",
    help=(
        "Shows source tables, templates, uploads, final-status overrides, and "
        "manual role reports. The app loads its normal inputs automatically."
    ),
)
age_minutes = context_age_minutes()
if slate.sport == Sport.NFL:
  with st.expander(
      f"Pre-lock details · {len(prelock.unavailable_player_ids)} excluded · "
      f"{len(actionable_attention_ids)} need review",
      icon=":material/health_and_safety:",
  ):
    section_intro(
        "Pre-lock check",
        "Current availability and role signals are checked again before optimization.",
        icon=":material/health_and_safety:",
    )
    data_health = st.session_state.get("historical_data_health", {})
    if data_health:
        stats_week = data_health.get("stats_week")
        snap_week = data_health.get("snap_week")
        target_week = data_health.get("target_week")
        st.caption(
            f"Model inputs · stats through Week {stats_week or '—'} · "
            f"snaps through Week {snap_week or '—'} · forecasting Week {target_week or '—'}"
        )
        expected_week = (target_week - 1) if isinstance(target_week, int) else None
        if expected_week and (
            stats_week is None or stats_week < expected_week
            or snap_week is None or snap_week < expected_week - 1
        ):
            st.warning(
                "Some model inputs are older than expected. Refresh historical data before lock.",
                icon=":material/database:",
            )
    if age_minutes is not None:
        freshness = "just now" if age_minutes < 1 else f"{age_minutes:.0f} minutes ago"
        st.caption(
            f"Injuries and depth chart checked {freshness} · {len(player_context)} matched · "
            f"{len(prelock.unmatched_player_ids)} unmatched"
        )
        if age_minutes > 30:
            st.warning(
                "Role data is more than 30 minutes old. Refresh it before finalizing entries.",
                icon=":material/update:",
            )
    if prelock.unavailable_player_ids:
        st.markdown(
            f":red-badge[{len(prelock.unavailable_player_ids)} unavailable] Automatically excluded"
        )
    if prelock.questionable_player_ids:
        names = ", ".join(
            sorted(players[player_id].name for player_id in prelock.questionable_player_ids if player_id in players)
        )
        st.markdown(f":orange-badge[{len(prelock.questionable_player_ids)} injury watch] {names}")
    if prelock.backup_quarterback_ids:
        names = ", ".join(
            sorted(players[player_id].name for player_id in prelock.backup_quarterback_ids if player_id in players)
        )
        st.markdown(f":blue-badge[{len(prelock.backup_quarterback_ids)} backup QBs] {names}")
    if prelock.subordinate_skill_player_ids:
        names = ", ".join(
            sorted(
                players[player_id].name
                for player_id in prelock.subordinate_skill_player_ids
                if player_id in players
            )[:8]
        )
        st.markdown(
            f":orange-badge[{len(prelock.subordinate_skill_player_ids)} role risks] "
            f"{names}"
        )
    if prelock.unmatched_player_ids:
        unmatched_names = sorted(
            players[player_id].name
            for player_id in prelock.unmatched_player_ids
            if player_id in players
        )
        preview = ", ".join(unmatched_names[:6])
        remainder = len(unmatched_names) - 6
        st.caption(
            "No live role match: " + preview
            + (f" and {remainder} more" if remainder > 0 else "")
            + ". Review these players manually."
        )
    if prelock.games_starting_soon:
        st.warning(
            f"{len(prelock.games_starting_soon)} game(s) start within three hours: "
            + ", ".join(game.split(maxsplit=1)[0] for game in prelock.games_starting_soon),
            icon=":material/schedule:",
        )
    elif prelock.timed_games < prelock.total_games:
        st.caption(
            f"Start times were available for {prelock.timed_games} of {prelock.total_games} games. "
            "Confirm contest lock time on the platform."
        )
    if weekly_context:
        st.caption(
            f"Weekly context loaded automatically for {len(weekly_context)} teams."
        )
    if weekly_context and show_optional_tools:
        st.markdown("**Weekly game context**")
        st.caption(
            "Rest, travel, practice participation, weather, and opponent defensive "
            "injuries are preserved with this run. These are decision aids; softer "
            "signals do not silently override the projection model."
        )
        briefing_rows = []
        for item in weekly_context:
            practice = dict(item.practice_counts)
            briefing_rows.append({
                "Team": item.team,
                "Opponent": item.opponent,
                "Rest": item.rest_days if item.rest_days is not None else "—",
                "Travel": f"{item.travel_miles:,} mi" if item.travel_miles else "Home",
                "Weather": (
                    "Indoor" if (item.roof or "").lower() in {"dome", "closed"}
                    else " · ".join(filter(None, (
                        f"{item.temperature_f:.0f}°" if item.temperature_f is not None else "",
                        f"{item.wind_mph:.0f} mph wind" if item.wind_mph is not None else "",
                        f"{item.precipitation_probability:.0f}% precip" if item.precipitation_probability is not None else "",
                        item.weather_summary or "",
                    ))) or "Pending"
                ),
                "Practice": " · ".join(
                    f"{label} {practice.get(label, 0)}" for label in ("DNP", "LP", "FP")
                    if practice.get(label)
                ) or "No flags",
                "Opponent D injuries": len(item.defensive_absences),
                "Watch": " · ".join(item.notes) or "Normal",
            })
        st.dataframe(
            pd.DataFrame(briefing_rows), hide_index=True, width="stretch",
            column_config={
                "Team": st.column_config.TextColumn(width="small"),
                "Opponent": st.column_config.TextColumn(width="small"),
                "Watch": st.column_config.TextColumn(width="large"),
            },
        )
        if weekly_adjustments:
            st.info(
                f"Live weather made a bounded adjustment to {len(weekly_adjustments)} "
                "player projection(s). Open the player table to review the updated "
                "median, range, and confidence reason.",
                icon=":material/air:",
            )
        if health.get("season") and health.get("target_week"):
            if practice_trajectories:
                st.markdown("**Practice movement**")
                st.dataframe(
                    pd.DataFrame([{
                        "Player": item.name,
                        "Team": item.team,
                        "Week": list(item.observations),
                        "Latest": item.latest,
                        "Trend": "Improving" if item.improving else "Monitor",
                    } for item in practice_trajectories]),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Player": st.column_config.TextColumn(pinned=True),
                        "Week": st.column_config.ListColumn("Practice week"),
                    },
                )
        coach_actions = st.columns(2)
        coach_actions[0].download_button(
            "Download coach-report template",
            coach_signal_csv_template(slate),
            file_name="coach-role-signals.csv",
            mime="text/csv",
            icon=":material/download:",
            width="stretch",
        )
        with coach_actions[1]:
            coach_upload = compact_file_uploader(
                "Add coach reports",
                "Upload coach reports",
                type=("csv",),
                key=f"coach-signals-{hash(slate)}",
                help="Optional. Upload attributed coach comments using the template.",
            )
        if coach_upload is not None:
            try:
                coach_content = coach_upload.getvalue()
                coach_hash = hashlib.sha256(coach_content).hexdigest()
                coach_signals = import_coach_signals(coach_content)
                st.session_state["coach_signals"] = coach_signals
                coach_changed = st.session_state.get("coach_signals_hash") != coach_hash
                if coach_changed:
                    st.session_state["coach_signals_hash"] = coach_hash
                    st.session_state["player_context"] = apply_coach_signals_to_player_context(
                        slate,
                        tuple(st.session_state.get("player_context", ())),
                        coach_signals,
                    )
                health = st.session_state.get("historical_data_health", {})
                season_value = health.get("season")
                week_value = health.get("target_week")
                if season_value and week_value:
                    st.session_state["weekly_context_snapshot"] = weekly_context_snapshot(
                        weekly_context,
                        season=season_value,
                        week=week_value,
                        checked_at=st.session_state.get("weekly_context_checked_at"),
                        coach_signals=coach_signals,
                        slate=slate,
                        player_context=tuple(st.session_state.get("player_context", ())),
                    )
                st.success(f"Loaded {len(coach_signals)} attributed coach signal(s).")
                if coach_changed:
                    st.rerun()
            except (UnicodeDecodeError, ValueError) as exc:
                st.error(str(exc))
        if coach_signals := st.session_state.get("coach_signals"):
            st.caption(
                "Coach signals · " + ", ".join(
                    f"{item.player}: {item.signal}" for item in coach_signals[:6]
                )
            )
        if news_candidates := st.session_state.get("nfl_news_candidates"):
            st.caption(
                "Recent team news loaded automatically. Reports are matched to slate "
                "players; open the source before recording a coach-role signal."
            )
            st.dataframe(
                pd.DataFrame([{
                    "Player": ", ".join(item.matched_players),
                    "Team": item.team,
                    "Topics": list(item.topics),
                    "Report": item.title,
                    "Source": item.source,
                    "Open": item.url,
                } for item in news_candidates[:30]]),
                hide_index=True,
                width="stretch",
                column_config={
                    "Player": st.column_config.TextColumn(pinned=True),
                    "Topics": st.column_config.MultiselectColumn(color="auto"),
                    "Open": st.column_config.LinkColumn("Open", display_text="Read"),
                },
            )
            if automatic_news_signals := st.session_state.get(
                "automatic_news_role_signals"
            ):
                st.info(
                    f"{len(automatic_news_signals)} explicit first-party workload "
                    "signal(s) were applied automatically. Ambiguous reports remain "
                    "review-only.",
                    icon=":material/auto_awesome:",
                )
    prop_error = st.session_state.get("nfl_props_error")
    live_errors = tuple(filter(None, (
        st.session_state.get("player_context_error"),
        st.session_state.get("nfl_news_error"),
        prop_error,
    )))
    if live_errors:
        quota_exhausted = bool(
            prop_error and "OUT_OF_USAGE_CREDITS" in prop_error
        )
        if quota_exhausted:
            st.warning(
                "The Odds API usage quota is exhausted. Player props cannot load "
                "until the provider resets the account credits. Injury, depth, "
                "weather, news, and historical-role safeguards remain active.",
                icon=":material/account_balance_wallet:",
            )
        else:
            st.warning(
                "Some live context could not be loaded automatically. Saved data "
                "remains available; retry before lock if the issue persists.",
                icon=":material/cloud_off:",
            )
        if not quota_exhausted and st.button(
            "Retry live data",
            icon=":material/refresh:",
            width="stretch",
            key="retry-live-context",
        ):
            for key in (
                "automatic_context_key", "automatic_news_key", "automatic_props_key",
                "player_context_last_attempted_at", "nfl_news_last_attempted_at",
                "nfl_props_last_attempted_at",
            ):
                st.session_state.pop(key, None)
            st.rerun()
    final_status_upload = None
    if show_optional_tools:
        st.markdown("**Final active/inactive report**")
        st.caption(
            "Optional, but strongest before lock. Enter ACTIVE, INACTIVE, or OUT for "
            "confirmed players. This supersedes stale salary and practice statuses and "
            "is saved inside the run package."
        )
        final_status_actions = st.columns(2)
        final_status_actions[0].download_button(
            "Download status template",
            final_status_csv_template(slate),
            file_name="nfl-final-status-template.csv",
            mime="text/csv",
            icon=":material/download:",
            width="stretch",
        )
        with final_status_actions[1]:
            final_status_upload = compact_file_uploader(
                "Add final statuses",
                "Upload completed status file",
                type=("csv",),
                key=(
                    f"final-status-upload-{hash(slate)}-"
                    f"{st.session_state.get('final_status_upload_version', 0)}"
                ),
                help="Optional. Upload confirmed ACTIVE, INACTIVE, or OUT statuses using the template.",
            )
    if final_status_upload is not None:
        final_status_content = final_status_upload.getvalue()
        final_status_hash = hashlib.sha256(final_status_content).hexdigest()
        if st.session_state.get("final_status_hash") != final_status_hash:
            try:
                final_statuses = import_final_status_csv(slate, final_status_content)
                combined = apply_final_status_overrides(player_context, final_statuses)
                st.session_state["final_status_context"] = final_statuses
                st.session_state["final_status_content"] = final_status_content
                st.session_state["final_status_name"] = final_status_upload.name
                st.session_state["final_status_hash"] = final_status_hash
                st.session_state["final_status_checked_at"] = datetime.now(timezone.utc)
                store_player_context(
                    combined,
                    "Sleeper + nflverse depth and injury data + uploaded final active/inactive report",
                )
                st.toast(
                    f"Applied {len(final_statuses)} final player statuses.",
                    icon=":material/check_circle:",
                )
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    final_statuses = tuple(st.session_state.get("final_status_context", ()))
    if final_statuses:
        active_count = sum(item.active is True for item in final_statuses)
        coverage = len(final_statuses) / max(1, len(slate.players))
        st.success(
            f"Final report applied: {active_count} active · "
            f"{len(final_statuses) - active_count} inactive/out · "
            f"{coverage:.0%} of slate confirmed",
            icon=":material/verified:",
        )
        if show_optional_tools and st.button(
            "Clear final-status report",
            icon=":material/delete_sweep:",
            width="stretch",
            key=f"clear-final-status-{hash(slate)}",
        ):
            for key in (
                "final_status_context", "final_status_content", "final_status_name",
                "final_status_hash", "final_status_checked_at",
            ):
                st.session_state.pop(key, None)
            st.session_state["final_status_upload_version"] = (
                st.session_state.get("final_status_upload_version", 0) + 1
            )
            try:
                refreshed = fetch_player_context(slate, "data/cache", max_age_hours=.5)
                refreshed = merge_refreshed_player_context(refreshed)
                store_player_context(refreshed)
            except (OSError, ValueError) as exc:
                st.session_state["player_context"] = ()
                st.session_state["player_context_error"] = str(exc)
                st.session_state["player_context_built_at"] = None
            st.session_state.pop(f"build-exclusions-{hash(slate)}", None)
            st.session_state.pop(f"build-max-once-{hash(slate)}", None)
            st.toast("Final-status overrides cleared.", icon=":material/check_circle:")
            st.rerun()
    odds_key = _odds_api_key()
    estimated_prop_cost = len(slate.games) * len(PROP_MARKETS)
    if odds_key:
        if st.session_state.get("nfl_prop_checked_at"):
            remaining = st.session_state.get("nfl_prop_credits_remaining")
            st.caption(
                f"Betting roles loaded automatically · {prop_matches} players matched"
                + (f" · {remaining} API credits remaining" if remaining is not None else "")
            )
        elif slate.contest_format == ContestFormat.CLASSIC:
            st.caption(
                "Player-prop markets are not auto-requested for full Classic slates "
                f"because one refresh can cost up to {estimated_prop_cost} API credits. "
                "Game, injury, role, weather, and news context still load automatically."
            )
    else:
        st.caption(
            "Add THE_ODDS_API_KEY to Streamlit secrets to enable current NFL "
            "player-prop role confirmation."
        )
    if show_optional_tools:
        st.markdown("**Late role report**")
        st.caption(
            "Use confirmed beat-report, coach, or inactive-list information when the "
            "depth chart no longer describes the expected workload. The run archive "
            "will save the adjustment and your note."
        )
    role_candidates = sorted(
        (
            player_id for player_id, player in players.items()
            if player.primary_position != Position.DST
        ),
        key=lambda player_id: (players[player_id].team, players[player_id].name),
    )
    role_player_id = st.selectbox(
        "Player affected by the report",
        role_candidates,
        index=None,
        format_func=label,
        placeholder="Choose a player",
        key=f"role-report-player-{hash(slate)}",
        help="Only add a report when it materially changes the expected game-day role.",
    ) if show_optional_tools else None
    role_choice = st.segmented_control(
        "Expected workload",
        ("Expanded", "Normal", "Committee", "Limited"),
        default="Normal",
        width="stretch",
        help=(
            "Expanded adds 10%; Committee removes 15%; Limited removes 40%. "
            "Normal leaves the median unchanged and suppresses a stale depth-chart penalty."
        ),
        key=f"role-report-choice-{hash(slate)}",
    ) if show_optional_tools else "Normal"
    role_note = st.text_input(
        "What changed?",
        placeholder="Example: coach said he will not lead the backfield",
        key=f"role-report-note-{hash(slate)}",
    ) if show_optional_tools else ""
    role_buttons = st.columns(2) if show_optional_tools else (None, None)
    if show_optional_tools and role_buttons[0].button(
        "Apply role report",
        type="primary",
        width="stretch",
        disabled=role_player_id is None or not role_note.strip(),
        key=f"apply-role-report-{hash(slate)}",
    ):
        store_role_report(role_player_id, role_choice.casefold(), role_note)
        st.rerun()
    selected_context = context_by_id.get(role_player_id) if role_player_id else None
    if show_optional_tools and role_buttons[1].button(
        "Clear selected report",
        width="stretch",
        disabled=selected_context is None or not selected_context.expected_role,
        key=f"clear-role-report-{hash(slate)}",
    ):
        store_role_report(role_player_id, None, "")
        st.rerun()
    active_role_reports = [item for item in player_context if item.expected_role]
    if show_optional_tools and active_role_reports:
        st.dataframe(
            [
                {
                    "Player": players[item.platform_id].name,
                    "Team": players[item.platform_id].team,
                    "Expected role": item.expected_role.title(),
                    "Evidence": item.role_note or "—",
                }
                for item in active_role_reports
                if item.platform_id in players
            ],
            hide_index=True,
            width="stretch",
        )
else:
    current_projection_key = st.session_state.get("projection_key") or ()
    cfb_model = (
        "recent-form forecast"
        if current_projection_key
        and current_projection_key[0] == CFB_FORECAST_MODEL_VERSION
        else "platform-average baseline"
    )
    with st.container(border=True):
        section_intro(
            "College player check",
            "Combine salary-file designations with a current availability and depth-chart snapshot before lock.",
            icon=":material/sports_football:",
        )
        unavailable_count = len(prelock.unavailable_player_ids)
        questionable_count = len(prelock.questionable_player_ids)
        st.caption(
            f"{unavailable_count} unavailable · {questionable_count} injury watch · "
            f"{cfb_model}"
        )
        context_file = None
        if show_optional_tools:
            st.download_button(
                "Download availability template",
                player_context_csv_template(slate),
                "cfb-player-context.csv",
                "text/csv",
                icon=":material/download:",
                width="stretch",
            )
            context_file = compact_file_uploader(
                "Add availability or depth chart",
                "Current availability / depth-chart CSV",
                type="csv",
                key=f"cfb-player-context-{hash(slate)}",
                help=(
                    "Use the template above. Status values such as OUT or QUESTIONABLE, "
                    "depth order, and active=false feed directly into exclusions and role limits. "
                    "To add a new starter with no season usage, set depth_chart_position=1, "
                    "active=true, and enter a positive verified_projection."
                ),
            )
        if context_file is not None:
            content = context_file.getvalue()
            context_hash = hashlib.sha256(content).hexdigest()
            if st.session_state.get("cfb_player_context_hash") != context_hash:
                try:
                    imported_context = import_player_context_csv(slate, content)
                    store_player_context(
                        imported_context,
                        f"Uploaded CFB context: {context_file.name}",
                    )
                    st.session_state["cfb_player_context_hash"] = context_hash
                    st.toast(
                        f"Matched current context for {len(imported_context)} players.",
                        icon=":material/check_circle:",
                    )
                    st.rerun()
                except (UnicodeError, ValueError) as exc:
                    st.error(str(exc), icon=":material/error:")
        if player_context:
            st.caption(
                f"Current role snapshot matched {len(player_context)} players · "
                f"{st.session_state.get('player_context_source', 'uploaded context')}"
            )
        if cfb_model == "recent-form forecast":
            platform_average_by_id = {
                player.platform_id: player.platform_average
                for player in slate.players
            }
            adjusted = sum(
                1 for projection in projections
                if platform_average_by_id.get(projection.platform_id) is not None
                and abs(
                    projection.projected_points
                    - platform_average_by_id[projection.platform_id]
                ) >= .05
            )
            st.caption(
                f"{adjusted} players were adjusted using current-season game history. "
                "Players without verified current-season usage are removed from the pool."
            )
        ownership_count = sum(
            projection.projected_ownership is not None
            for projection in projections
        )
        if ownership_count:
            st.caption(
                f"Ownership leverage uses a slate-relative estimate for "
                f"{ownership_count} players—not reported contest ownership."
            )
        usage_adjustments = tuple(
            st.session_state.get("cfb_usage_adjustments", ())
        )
        if st.session_state.get("cfb_usage_snapshot"):
            downgraded = sum(item.factor < 1 for item in usage_adjustments)
            upgraded = sum(item.factor > 1 for item in usage_adjustments)
            st.caption(
                "CFBD season role cross-check applied automatically · "
                f"{upgraded} workload boosts · {downgraded} low-usage reductions."
            )
        elif st.session_state.get("cfb_usage_warning"):
            st.warning(
                st.session_state["cfb_usage_warning"],
                icon=":material/cloud_off:",
            )
        if cfb_game_environments:
            st.caption(
                f"Betting context matched {len(cfb_game_environments)} teams from "
                f"{st.session_state.get('cfb_lines_name') or 'the uploaded lines file'}. "
                "Projection effects are capped at ±6%."
            )
        elif st.session_state.get("cfb_odds_warning"):
            st.warning(
                st.session_state["cfb_odds_warning"],
                icon=":material/cloud_off:",
            )
        likely_backup_qbs = sorted(
            players[player_id].name
            for player_id in suggested_excluded
            if player_id in players
            and players[player_id].primary_position == Position.QB
        )
        if likely_backup_qbs:
            st.warning(
                "Likely backup QB safeguard: " + ", ".join(likely_backup_qbs)
                + ". They are preselected for exclusion; confirm before building.",
                icon=":material/shield:",
            )
        cfb_context_confirmed = st.checkbox(
            "I checked final availability and starting quarterbacks for this slate",
            key=f"cfb-final-status-confirmed-{hash(slate)}",
            help=(
                "Confirm this only after reviewing official team or conference updates. "
                "The optimizer cannot infer every late scratch from historical usage."
            ),
        )

if not player_context and st.session_state.get("player_context_error"):
    st.warning(
        "Current role data could not be refreshed. Historical safeguards are still active; review backups manually.",
        icon=":material/cloud_off:",
    )

with st.container(border=True):
    section_intro(
        "Your entries",
        "Three lineups is the recommended tournament setup. The optimizer diversifies them automatically.",
        icon=":material/format_list_numbered:",
    )
    lineup_count = int(st.number_input(
        "Number of lineups", min_value=1, max_value=20, value=3, step=1,
        key=f"build-lineup-count-{slate.contest_format.value}",
        help="The number of separate contest entries you want the optimizer to create.",
    ))

minimum_classic_quarterbacks = 2 if slate.sport == Sport.CFB else 0
if (
    slate.sport == Sport.CFB
    and slate.platform == Platform.FANDUEL
    and slate.contest_format == ContestFormat.CLASSIC
):
    require_two_quarterbacks = st.toggle(
        "Require two quarterbacks",
        value=True,
        key="build-fanduel-cfb-two-quarterbacks",
        help="Turn off to let an eligible running back or receiver fill Super FLEX.",
    )
    minimum_classic_quarterbacks = 2 if require_two_quarterbacks else 1

minimum_unique = default_unique
maximum_player_exposure = .67
include_ceiling_lineup = True
run_label = ""
locked = []
required_once = []
max_once = list(suggested_max_once)
if slate.contest_format == ContestFormat.CLASSIC:
    maximum_qb_exposure = .67
    maximum_dst_exposure = .34
    require_qb_stack = True
    require_bring_back = False
else:
    maximum_multiplier_exposure = .34
    maximum_players_per_team = DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM
    maximum_kickers_and_defenses = DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES

customize_strategy = st.toggle(
    "Customize strategy",
    help="Reveal expert controls for exposure, stacking, locks, ownership, and lineup diversity.",
)
if customize_strategy:
    optional_label("Advanced strategy")
    with st.container(border=True):
        section_intro(
            "Portfolio strategy",
            "The recommended defaults are selected. Adjust these only when you have a specific tournament plan.",
            icon=":material/tune:",
        )
        minimum_unique = int(st.number_input(
            "Minimum unique players", min_value=1,
            max_value=6 if slate.contest_format == ContestFormat.SINGLE_GAME else 9,
            value=default_unique, step=1,
            key=f"build-minimum-unique-{slate.contest_format.value}",
            help="How many players must change from one lineup to the next.",
        ))
        maximum_player_exposure = int(st.number_input(
            "Maximum player exposure (%)", min_value=5, max_value=100, value=67, step=5,
            key=f"build-player-exposure-{slate.contest_format.value}",
            help="Caps how often a player can appear across the portfolio.",
        )) / 100
        include_ceiling_lineup = st.toggle(
            "Make the final lineup ceiling-focused", value=True,
            key=f"build-ceiling-lineup-{slate.contest_format.value}",
            help="Builds the final entry around upside instead of median projection.",
        )
        run_label = st.text_input(
            "Run label (optional)", placeholder="Wednesday baseline or Sunday final",
            key=f"build-run-label-{slate.platform.value}-{slate.contest_format.value}",
        )
        if slate.contest_format == ContestFormat.CLASSIC:
            maximum_qb_exposure = int(st.number_input(
                "Maximum QB exposure (%)", 5, 100, 67, 5, key="build-qb-exposure",
                help="Limits how many lineups can use the same quarterback.",
            )) / 100
            maximum_dst_exposure = int(st.number_input(
                "Maximum defense exposure (%)", 5, 100, 34, 5, key="build-dst-exposure",
                help="Limits how many lineups can use the same defense.",
            )) / 100
            require_qb_stack = st.toggle(
                "Require a QB stack", value=True, key="build-qb-stack",
                help="Pairs each quarterback with at least one of his receivers.",
            )
            require_bring_back = st.toggle(
                "Require an opponent bring-back", value=False,
                disabled=not require_qb_stack, key="build-bring-back",
                help=(
                    "Optional for large Classic slates. Recent top-field lineups used "
                    "bring-backs often, but not consistently enough to require one in "
                    "every entry."
                ),
            )
        else:
            maximum_multiplier_exposure = int(st.number_input(
                "Maximum MVP/Captain exposure (%)", 5, 100, 34, 5,
                key="build-multiplier-exposure",
            )) / 100
            maximum_players_per_team = int(st.number_input(
                "Maximum players from one team", 3, 5,
                DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM,
                key="build-maximum-team-players",
                help=(
                    "Five permits 5–1 constructions that repeatedly appear near the "
                    "top of large-field Showdown contests. Choose four only when you "
                    "specifically want more balanced team exposure."
                ),
            ))
            maximum_kickers_and_defenses = int(st.number_input(
                "Maximum kickers and defenses", 0, 3,
                DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES,
                key="build-maximum-kicker-defense",
                help=(
                    "Two preserves double-kicker and kicker/defense paths that appeared "
                    "in three of our first six verified Showdown winners."
                ),
            ))

        locked = st.multiselect(
            "Lock into every lineup",
            tuple(pid for pid in players if pid not in suggested_excluded),
            format_func=label,
            key=f"build-locks-{hash(slate)}",
            help=(
                "Requires each selected player in every generated lineup. "
                "In Showdown, this does not force the Captain/MVP slot."
            ),
        )
        if slate.contest_format == ContestFormat.SINGLE_GAME and lineup_count > 1:
            required_once = st.multiselect(
                "Include in at least one lineup",
                tuple(
                    pid for pid in players
                    if pid not in suggested_excluded and pid not in locked
                ),
                format_func=label,
                key=f"build-required-once-{hash(slate)}",
                help=(
                    "Guarantees portfolio exposure without forcing the player into "
                    "every lineup. Use this for a credible trend or game-script path "
                    "you want represented once."
                ),
            )
        else:
            required_once = ()
        max_once = st.multiselect(
            "Max once", tuple(pid for pid in players if pid not in locked),
            default=tuple(pid for pid in suggested_max_once if pid not in locked),
            format_func=label, key=f"build-max-once-{hash(slate)}",
            help="Automatically selected low-floor values can appear in only one lineup.",
        )
        if slate.sport == Sport.NFL:
            consensus = compact_file_uploader(
                "Add external projections",
                "External projections CSV",
                type="csv",
                key=f"external-projections-{hash(slate)}",
                help=(
                    "Columns: name, team, projected_points, with platform_id optional. "
                    "The external median receives 35% weight and is safety-capped."
                ),
            )
            if consensus:
                consensus_content = consensus.getvalue()
                consensus_hash = hashlib.sha256(consensus_content).hexdigest()
                if st.session_state.get("external_projection_hash") != consensus_hash:
                    try:
                        unblended = tuple(
                            st.session_state.get("unblended_base_projections", ())
                        ) or canonical_base_projections
                        blended, consensus_matches = apply_uploaded_projection_consensus(
                            slate, unblended, consensus.name, consensus_content
                        )
                        if not consensus_matches:
                            raise ValueError(
                                "external projection file did not match any slate players"
                            )
                        st.session_state["unblended_base_projections"] = unblended
                        st.session_state["base_projections"] = blended
                        st.session_state["external_projection_hash"] = consensus_hash
                        st.session_state["external_projection_content"] = consensus_content
                        st.session_state["external_projection_name"] = consensus.name
                        st.session_state["external_projection_matches"] = consensus_matches
                        st.toast(
                            f"Blended external projections for {consensus_matches} players.",
                            icon=":material/compare_arrows:",
                        )
                        st.rerun()
                    except (OSError, ValueError) as exc:
                        st.error(f"Could not blend external projections: {exc}")
            if st.session_state.get("external_projection_hash"):
                st.caption(
                    f"Consensus active · {st.session_state.get('external_projection_matches', 0)} "
                    "players matched · 35% external / 65% internal"
                )
                if st.button(
                    "Remove external projection blend",
                    width="stretch",
                    key=f"remove-external-projections-{hash(slate)}",
                ):
                    original = tuple(
                        st.session_state.get("unblended_base_projections", ())
                    )
                    if original:
                        st.session_state["base_projections"] = original
                    for key in (
                        "unblended_base_projections", "external_projection_hash",
                        "external_projection_content", "external_projection_name",
                        "external_projection_matches",
                    ):
                        st.session_state.pop(key, None)
                    # Re-run any still-uploaded ownership file against the
                    # restored internal baseline on the next render.
                    st.session_state.pop("ownership_hash", None)
                    st.rerun()
        ownership = compact_file_uploader(
            "Add projected ownership",
            "Projected ownership CSV",
            type="csv",
            key=f"ownership-upload-{hash(slate)}",
            help=(
                "The free in-house estimate is used automatically. If you have a CSV, "
                "common columns such as Player, Team, Own%, pOWN%, and Projected "
                "Ownership are accepted; unmatched players keep an internal estimate."
            ),
        )
        if ownership:
            content = ownership.getvalue()
            ownership_hash = hashlib.sha256(content).hexdigest()
            if st.session_state.get("ownership_hash") != ownership_hash:
                try:
                    canonical_base_projections, matches = apply_uploaded_ownership(
                        slate, canonical_base_projections, ownership.name, content
                    )
                    base_projections = restore_verified_cfb_starters(
                        slate, canonical_base_projections, player_context
                    )
                    projections, role_adjustments = apply_current_role_adjustments(
                        slate, base_projections, player_context
                    )
                    projections, opportunity_assessments = apply_opportunity_risk(
                        slate, projections, player_context
                    )
                    projections = estimate_nfl_ownership(slate, projections)
                    projections = apply_projection_confidence(
                        slate, projections, player_context,
                        context_age_minutes=context_age_minutes(),
                    )
                    # Keep the canonical model output separate from temporary
                    # context-based starter restorations. If a verification is
                    # corrected later, the player must disappear on rerun.
                    st.session_state["base_projections"] = canonical_base_projections
                    st.session_state["projections"] = projections
                    st.session_state["role_adjustments"] = role_adjustments
                    st.session_state["ownership_hash"] = ownership_hash
                    st.session_state["ownership_content"] = content
                    st.session_state["ownership_name"] = ownership.name
                    st.toast(f"Matched ownership for {matches} players.", icon=":material/check:")
                    st.rerun()
                except (OSError, ValueError) as exc:
                    st.error(f"Could not apply ownership projections: {exc}")

portfolio_label = "3-max tournament" if lineup_count == 3 else f"{lineup_count}-lineup portfolio"
st.subheader("Player review")
status_view = st.segmented_control(
    "Status filter",
    ("All", "Available", "Flagged", "Unavailable"),
    default="Flagged",
    label_visibility="collapsed",
    width="stretch",
)
unavailable_statuses = {"IR", "O", "OUT"}
automatic_changes_by_player: dict[str, list[str]] = {}
for change in automatic_change_rows:
    automatic_changes_by_player.setdefault(
        normalized_display_name(change["Player"]), []
    ).append(f'{change["Signal"]} {change["Impact"]}')
receiver_matchup_by_player = {
    (item.receiver_team, normalized_display_name(item.receiver)): item
    for item in slate_wr_cb_matchups
}


def include_in_status_view(player) -> bool:
    status = (player.status or "").strip().upper()
    context_flagged = player.platform_id in (
        prelock.questionable_player_ids
        | prelock.unavailable_player_ids
        | prelock.backup_quarterback_ids
        | prelock.subordinate_skill_player_ids
    )
    opportunity_flagged = (
        (opportunity := opportunity_by_id.get(player.platform_id)) is not None
        and opportunity.tier in {"Watch", "Fragile"}
    )
    if status_view == "Available":
        return not status and not context_flagged and not opportunity_flagged
    if status_view == "Flagged":
        return player.platform_id in actionable_attention_ids
    if status_view == "Unavailable":
        return (
            status in unavailable_statuses
            or player.platform_id in prelock.unavailable_player_ids
        )
    return True


pool_rows = []
for player in players.values():
    if not include_in_status_view(player):
        continue
    projection = projection_by_id[player.platform_id]
    role_adjustment = role_adjustment_by_id.get(player.platform_id)
    opportunity = opportunity_by_id.get(player.platform_id)
    context = context_by_id.get(player.platform_id)
    model_signals = automatic_changes_by_player.get(
        normalized_display_name(player.name), []
    )
    receiver_matchup = receiver_matchup_by_player.get(
        (player.team, normalized_display_name(player.name))
    )
    row = {
        "Player": player.name,
        "Pos": player.primary_position.value,
        "Team": player.team,
        "Opp": player.opponent,
        "Status": player.status or "Available",
        "Salary": player.salary,
        "Projection": projection.projected_points,
        "P90": projection.p90 if projection.p90 is not None else projection.ceiling,
        "Model signal": " · ".join(model_signals) if model_signals else "No numeric change",
        "WR/CB": (
            f"{receiver_matchup.defender} · "
            + ("projected shadow" if receiver_matchup.projected_shadow else receiver_matchup.defender_position)
            if receiver_matchup else "—"
        ),
        "Alignment": context.alignment if context and context.alignment else "—",
        "Bust %": (
            100 * projection.bust_probability
            if projection.bust_probability is not None else None
        ),
        "Risk cap %": (
            100 * suggested_exposure_limits[player.platform_id]
            if player.platform_id in suggested_exposure_limits else None
        ),
        "Confidence": projection.confidence_tier or "Unrated",
        "Confidence %": projection.confidence_score,
        "Confidence why": "; ".join(projection.confidence_reasons) or "—",
        "Opportunity": opportunity.tier if opportunity else "Unrated",
        "Opportunity %": opportunity.score if opportunity else None,
        "Opportunity why": "; ".join(opportunity.reasons) if opportunity else "—",
        "Prop markets": projection.prop_market_count,
        "Est. own %": projection.projected_ownership,
        "Status": (player.status or "Available").upper(),
        "Role": context_by_id[player.platform_id].role_label if player.platform_id in context_by_id else "—",
        "News role": (
            context_by_id[player.platform_id].expected_role.title()
            if player.platform_id in context_by_id
            and context_by_id[player.platform_id].expected_role else "—"
        ),
        "News evidence": (
            context_by_id[player.platform_id].role_note or "—"
            if player.platform_id in context_by_id else "—"
        ),
        "Role adj.": role_adjustment.factor if role_adjustment else 1.0,
        "Why": role_adjustment.reason if role_adjustment else "No current-role reduction",
    }
    if slate.sport == Sport.CFB:
        environment = cfb_game_environments.get(player.team.upper())
        row.update({
            "Game total": environment.game_total if environment else None,
            "Implied team": environment.implied_team_total if environment else None,
            "Line adj. %": (
                100 * (environment.projection_multiplier - 1)
                if environment else None
            ),
        })
    pool_rows.append(row)

with st.container(horizontal=True, vertical_alignment="center"):
    st.caption(f"{len(pool_rows)} players")
    show_advanced_player_metrics = st.toggle(
        "Advanced metrics",
        value=False,
        key=f"advanced-player-metrics-{hash(slate)}",
        help="Show model confidence, ownership, opportunity, betting, and role diagnostics.",
    )
if not pool_rows:
    st.caption("No players in this view.")
else:
    if show_advanced_player_metrics and slate.sport == Sport.NFL and slate.contest_format == ContestFormat.CLASSIC:
        health = st.session_state.get("historical_data_health", {})
        snapshot = st.session_state.get("projection_input_snapshot")
        if snapshot and health.get("season") and health.get("target_week"):
            targets = st.cache_data(
                recent_nfl_receiver_targets, max_entries=8, show_spinner=False,
            )(snapshot, int(health["season"]), int(health["target_week"]))
            if targets:
                for row in pool_rows:
                    counts = targets.get((normalized_display_name(row["Player"]), row["Team"]))
                    row["Recent targets / game"] = sum(counts) / len(counts) if counts else None
    st.dataframe(
        pd.DataFrame(pool_rows),
        column_config={
            "Salary": st.column_config.NumberColumn(format="$%d"),
            "Projection": st.column_config.NumberColumn(format="%.1f"),
            "P90": st.column_config.NumberColumn(format="%.1f"),
            "Recent targets / game": st.column_config.NumberColumn(
                format="%.1f",
                help="Recorded targets per game for WRs and TEs with workload evidence "
                "in at least two of their team’s last three games. Review alongside the "
                "player’s current role and modeled floor.",
            ),
            "Bust %": st.column_config.NumberColumn(format="%.0f%%"),
            "Risk cap %": st.column_config.NumberColumn(
                format="%.0f%%",
                help="Automatic portfolio cap from modeled bust risk, floor, current role, and availability.",
            ),
            "Confidence %": st.column_config.NumberColumn(
                format="%.0f%%",
                help="Evidence score from sample size, opportunity stability, outcome range, bust risk, data age, and current role context.",
            ),
            "Confidence": st.column_config.TextColumn(
                help="High is 75+, Medium is 55–74, Low is below 55, and Unrated lacks enough metadata.",
            ),
            "Confidence why": st.column_config.TextColumn(
                help="The evidence that raised or lowered this player's confidence score.",
            ),
            "Opportunity %": st.column_config.NumberColumn(
                format="%.0f%%",
                help="Current-role evidence from recent usage and snap trends, depth order, availability, floor, and bust risk.",
            ),
            "Opportunity": st.column_config.TextColumn(
                help="Strong, Usable, Watch, or Fragile. Fragile roles receive wider downside and stricter portfolio controls.",
            ),
            "Opportunity why": st.column_config.TextColumn(
                help="The evidence behind the current opportunity grade.",
            ),
            "Prop markets": st.column_config.NumberColumn(
                format="%d",
                help="Number of current consensus player-prop markets matched for this player.",
            ),
            "Est. own %": st.column_config.NumberColumn(
                format="%.1f%%",
                help="Estimated from this slate's salary, projection, value, ceiling, and position rank. It is not reported contest ownership.",
            ),
            "Game total": st.column_config.NumberColumn(format="%.1f"),
            "Implied team": st.column_config.NumberColumn(format="%.1f"),
            "Line adj. %": st.column_config.NumberColumn(
                format="%.1f%%",
                help="Projection adjustment from the team's implied score, capped at plus or minus 6%.",
            ),
            "Role adj.": st.column_config.NumberColumn(
                format="%.0f%%",
                help="Bounded multiplier from the current depth chart and any confirmed late role report.",
            ),
            "News role": st.column_config.TextColumn(
                help="Structured pre-lock workload report. This takes priority over nominal depth order.",
            ),
            "News evidence": st.column_config.TextColumn(
                help="The note recorded when the workload report was applied.",
            ),
            "Why": st.column_config.TextColumn(
                help="The specific current-role reason for any projection reduction."
            ),
            "Model signal": st.column_config.TextColumn(
                help="Automatic projection or ceiling changes already applied from role, weather, betting markets, or the secondary matchup.",
            ),
            "WR/CB": st.column_config.TextColumn(
                help="The pregame receiver/cornerback assignment. A shadow label is projected, not confirmed.",
            ),
            "Alignment": st.column_config.TextColumn(
                help="Primary depth-chart alignment such as X, Z, slot, left, or right.",
            ),
        },
        column_order=(
            None
            if show_advanced_player_metrics
            else (
                "Player", "Pos", "Team", "Projection", "Status", "Opportunity",
            )
        ),
        width="stretch",
        hide_index=True,
        height=min(210, 36 + len(pool_rows) * 35),
    )

exclusion_key = f"build-exclusions-{hash(slate)}"
adjust_exclusions = st.toggle(
    "Adjust player exclusions",
    value=False,
    key=f"show-{exclusion_key}",
    help=(
        "Unavailable players and clearly subordinate backup quarterbacks are "
        "excluded automatically. Open this only to override the recommendation."
    ),
)
if adjust_exclusions:
    excluded = st.multiselect(
        "Players to exclude",
        tuple(
            pid for pid in players
            if pid not in locked and pid not in required_once
        ),
        default=tuple(pid for pid in suggested_excluded if pid not in locked),
        format_func=label, key=exclusion_key,
        help="Excluded players cannot appear in any generated lineup.",
    )
else:
    excluded = tuple(pid for pid in suggested_excluded if pid not in locked)
locked_ids, excluded_ids = frozenset(locked), frozenset(excluded)
required_once_ids = frozenset(required_once) - locked_ids - excluded_ids
limited_ids = frozenset(max_once) - locked_ids - excluded_ids
if slate.sport == Sport.CFB:
    current_verified_context_ids = (
        verified_player_context_ids(player_context)
        | historically_verified_cfb_player_ids(tuple(projections))
    )
    pending_unverified_ids = tuple(
        player_id
        for player_id in st.session_state.get(cfb_pending_key, ())
        if player_id in players
        and player_id not in excluded_ids
        and player_id not in current_verified_context_ids
    )
    if pending_unverified_ids:
        with st.container(border=True):
            section_intro(
                "Verify selected college players",
                "These selected players lack both a meaningful current availability row and enough recent game participation to verify automatically.",
                icon=":material/fact_check:",
            )
            st.warning(
                "Confirm every player individually or exclude them. Generation remains blocked until all selected players are resolved.",
                icon=":material/gpp_maybe:",
            )
            st.download_button(
                "Download uncertain-player depth-chart template",
                player_context_csv_template(
                    slate, frozenset(pending_unverified_ids)
                ),
                "cfb-uncertain-player-context.csv",
                "text/csv",
                icon=":material/download:",
                width="stretch",
                help=(
                    "Complete this from an official team or conference source. "
                    "It contains only players selected by the provisional portfolio."
                ),
            )
            focused_context_file = compact_file_uploader(
                "Add completed player checks",
                "Upload completed uncertain-player checks",
                type="csv",
                key=f"cfb-focused-context-{hash(slate)}",
                help=(
                    "Depth order and active status are merged into the existing "
                    "slate context without removing earlier checks."
                ),
            )
            if focused_context_file is not None:
                focused_content = focused_context_file.getvalue()
                focused_hash = hashlib.sha256(focused_content).hexdigest()
                if st.session_state.get("cfb_focused_context_hash") != focused_hash:
                    try:
                        imported_context = import_player_context_csv(
                            slate, focused_content
                        )
                        merged_context = {
                            item.platform_id: item for item in player_context
                        }
                        merged_context.update({
                            item.platform_id: item for item in imported_context
                        })
                        store_player_context(
                            tuple(merged_context.values()),
                            "Official team/conference CFB checks",
                        )
                        st.session_state["cfb_focused_context_hash"] = focused_hash
                        st.toast(
                            f"Matched current context for {len(imported_context)} uncertain players.",
                            icon=":material/check_circle:",
                        )
                        st.rerun()
                    except (UnicodeError, ValueError) as exc:
                        st.error(str(exc), icon=":material/error:")
            cfb_acknowledged_ids = frozenset(st.multiselect(
                "Players personally checked against a current team or conference source",
                pending_unverified_ids,
                format_func=label,
                key=f"cfb-acknowledged-selected-{hash(slate)}",
                help="Selecting a player records a manual override in the run archive. It does not create injury or depth-chart data.",
            ))
ownership_coverage = (
    sum(item.projected_ownership is not None for item in projections) / len(projections)
    if projections else 0
)
ownership_source = (
    "uploaded"
    if ownership_coverage and st.session_state.get("ownership_hash")
    else "slate-relative estimate"
    if ownership_coverage and (
        slate.sport == Sport.CFB
        or slate.sport == Sport.NFL
    )
    else "model-provided"
    if ownership_coverage
    else None
)

strategy_parts = [
    f"{minimum_unique}-player uniqueness",
    f"{maximum_player_exposure:.0%} player exposure cap",
]
if slate.contest_format == ContestFormat.CLASSIC and require_qb_stack:
    strategy_parts.append("QB stack + bring-back" if require_bring_back else "QB stack")
elif slate.contest_format == ContestFormat.SINGLE_GAME:
    strategy_parts.append(f"{maximum_multiplier_exposure:.0%} MVP/Captain cap")
if include_ceiling_lineup:
    strategy_parts.append("final ceiling lineup")
if limited_ids:
    strategy_parts.append(f"{len(limited_ids)} max-once players")
if required_once_ids:
    strategy_parts.append(f"{len(required_once_ids)} represented at least once")
if ownership_coverage >= .75:
    strategy_parts.append("ownership leverage")
if customize_strategy:
    st.caption(" · ".join(strategy_parts))
if customize_strategy and ownership_source == "slate-relative estimate":
    st.caption(
        "Ownership leverage uses the free in-house slate model—not reported contest "
        "ownership. Its archived estimates are compared with final contest ownership "
        "so we can continue calibrating it."
    )
    if ownership_calibration is not None and ownership_calibration.applied:
        st.caption(
            "Historical ownership calibration applied automatically · "
            f"{ownership_calibration.slate_records} matching slates · "
            f"{ownership_calibration.player_samples} player observations."
        )

use_workload_simulation = False
if slate.sport == Sport.NFL and slate.contest_format == ContestFormat.SINGLE_GAME:
    use_workload_simulation = st.toggle(
        "Build with experimental Showdown simulation",
        key="showdown-workload-simulation",
        help="Builds and ranks lineups using shared offensive workloads, score-aware game paths, "
        "and dated backfield roles when available. "
        "Kickers, defenses, and players with no usable history keep fixed projections.",
    )


config_key = (
    st.session_state.get("projection_key"), ROLE_ADJUSTMENT_MODEL_VERSION,
    st.session_state.get("ownership_hash"),
    st.session_state.get("external_projection_hash"),
    st.session_state.get("nfl_prop_checked_at"),
    hash(slate), tuple(sorted(locked_ids)), tuple(sorted(required_once_ids)),
    tuple(sorted(excluded_ids)), tuple(sorted(limited_ids)),
    lineup_count, minimum_unique, maximum_player_exposure, include_ceiling_lineup,
    use_workload_simulation,
    maximum_qb_exposure if slate.contest_format == ContestFormat.CLASSIC else None,
    maximum_dst_exposure if slate.contest_format == ContestFormat.CLASSIC else None,
    require_qb_stack if slate.contest_format == ContestFormat.CLASSIC else None,
    require_bring_back if slate.contest_format == ContestFormat.CLASSIC else None,
    minimum_classic_quarterbacks if slate.contest_format == ContestFormat.CLASSIC else None,
    maximum_multiplier_exposure if slate.contest_format == ContestFormat.SINGLE_GAME else None,
    tuple(sorted((item.platform_id, item.factor) for item in role_adjustments)),
    tuple(sorted(cfb_acknowledged_ids)) if slate.sport == Sport.CFB else None,
)
st.session_state["current_config_key"] = config_key
if st.session_state.get("lineups") and st.session_state.get("lineup_config_key") != config_key:
    st.warning("Existing results are stale. Generate again before exporting.", icon=":material/update:")

with st.bottom:
    generate_clicked = st.button(
        f"Generate {lineup_count} lineup{'s' if lineup_count != 1 else ''} and review",
        type="primary", icon=":material/bolt:", width="stretch",
        key="generate-lineups-primary",
    )

if generate_clicked:
    try:
        if slate.sport == Sport.CFB and not cfb_context_confirmed:
            raise RuntimeError(
                "Confirm the final CFB availability and starting-quarterback check before generating."
            )
        generation_warning = None
        workload_comparison = None
        workload_simulation = None
        ceiling_lineup_number = lineup_count if include_ceiling_lineup else None
        cfb_replaced_unverified_names = ()
        quality_scenario_analysis = ()
        classic_candidate_diagnostics = {}
        showdown_candidate_diagnostics = []
        showdown_attempts = []
        live_context = player_context
        if slate.sport == Sport.NFL:
            # Final inactives are published close to kickoff and can change
            # inside the normal 15-minute context window. Check this small
            # authoritative feed on every generation so a recently activated
            # questionable player is not left stale.
            try:
                live_context = refresh_final_nfl_status_context(
                    slate, tuple(live_context)
                )
                st.session_state["player_context"] = live_context
            except (OSError, ValueError):
                pass
        live_age = context_age_minutes()
        if slate.sport == Sport.NFL and (live_age is None or live_age > 15):
            with st.spinner("Running the final player-news check…"):
                try:
                    live_context = fetch_player_context(
                        slate, "data/cache", max_age_hours=.25
                    )
                    live_context = merge_refreshed_player_context(live_context)
                    source = "Sleeper + nflverse depth and injury data"
                    if st.session_state.get("final_status_context"):
                        source += " + uploaded final active/inactive report"
                    store_player_context(live_context, source)
                except (OSError, ValueError) as exc:
                    st.session_state["player_context_error"] = str(exc)
                    generation_warning = add_generation_warning(generation_warning, (
                        "The final live player-news refresh failed, so the most recent "
                        "available snapshot was used. Confirm player availability before lock."
                    ))
        live_weekly_context = tuple(
            st.session_state.get("weekly_context", ())
        )
        weekly_age = attempt_age_minutes("weekly_context_checked_at")
        if (
            slate.sport == Sport.NFL
            and health.get("season")
            and health.get("target_week")
            and (weekly_age is None or weekly_age > 15)
        ):
            with st.spinner("Refreshing kickoff weather and weekly context…"):
                try:
                    checked_at = datetime.now(timezone.utc)
                    live_weekly_context = apply_live_weather(
                        build_weekly_context(
                            slate,
                            health["season"],
                            health["target_week"],
                            "data/cache",
                        )
                    )
                    live_snapshot = weekly_context_snapshot(
                        live_weekly_context,
                        season=health["season"],
                        week=health["target_week"],
                        checked_at=checked_at,
                        coach_signals=(
                            tuple(st.session_state.get("coach_signals", ()))
                            + tuple(st.session_state.get(
                                "automatic_news_role_signals", ()
                            ))
                        ),
                        slate=slate,
                        player_context=tuple(live_context),
                    )
                    st.session_state["weekly_context"] = live_weekly_context
                    st.session_state["weekly_context_checked_at"] = checked_at
                    st.session_state["weekly_context_snapshot"] = live_snapshot
                    append_weekly_snapshot_history(
                        f"data/cache/weekly_context/{health['season']}-week-"
                        f"{health['target_week']}.jsonl",
                        live_snapshot,
                    )
                except (OSError, ValueError) as exc:
                    generation_warning = add_generation_warning(
                        generation_warning,
                        "The final kickoff-weather refresh failed, so the latest "
                        "available weather snapshot was used.",
                    )
                    st.session_state["weekly_context_error"] = str(exc)
        projections, role_adjustments = apply_current_role_adjustments(
            slate, base_projections, tuple(live_context)
        )
        role_adjusted_projections = projections
        projections, opportunity_assessments = apply_opportunity_risk(
            slate, projections, tuple(live_context)
        )
        if slate.sport == Sport.CFB and not st.session_state.get("ownership_hash"):
            projections = estimate_cfb_ownership(slate, projections)
        else:
            projections = estimate_nfl_ownership(slate, projections)
        if (
            slate.sport in {Sport.NFL, Sport.CFB}
            and not st.session_state.get("ownership_hash")
        ):
            projections, ownership_calibration = calibrate_estimated_ownership(
                slate, projections, list_calibration_records()
            )
        projections = apply_projection_confidence(
            slate, projections, tuple(live_context),
            context_age_minutes=context_age_minutes(),
        )
        control_projections = projections
        projections, weekly_adjustments = apply_weekly_projection_context(
            slate,
            projections,
            live_weekly_context,
            practice_trajectories,
        )
        weather_adjusted_projections = projections
        if slate.sport == Sport.CFB:
            weekly_adjustments = tuple(
                st.session_state.get("cfb_weekly_adjustments", ())
            )
        defensive_profiles = ()
        defensive_matchup_adjustments = ()
        wr_cb_matchups = tuple(st.session_state.get("wr_cb_matchups", ()))
        if (
            slate.sport == Sport.NFL
            and health.get("season")
            and health.get("target_week")
        ):
            defensive_profiles = build_cornerback_profiles(
                slate,
                "data/cache",
                season=int(health["season"]),
                week=int(health["target_week"]),
            )
            if not wr_cb_matchups:
                try:
                    wr_cb_matchups = load_wr_cb_matchups(
                        int(health["season"]), "data/cache", max_age_hours=6,
                        timeout=3,
                    )
                except (ImportError, OSError, ValueError, json.JSONDecodeError):
                    wr_cb_matchups = ()
            projections, defensive_matchup_adjustments = apply_receiver_matchup_context(
                slate, tuple(projections), defensive_profiles,
                tuple(live_context), wr_cb_matchups,
            )
        weekly_context = live_weekly_context
        st.session_state["projections"] = projections
        st.session_state["role_adjustments"] = role_adjustments
        st.session_state["opportunity_assessments"] = opportunity_assessments
        st.session_state["weekly_projection_adjustments"] = weekly_adjustments
        st.session_state["defensive_matchup_profiles"] = defensive_profiles
        st.session_state["defensive_matchup_adjustments"] = defensive_matchup_adjustments
        st.session_state["wr_cb_matchups"] = wr_cb_matchups
        live_excluded = suggest_default_excluded_player_ids(
            slate, tuple(projections), live_context
        ) & players.keys()
        started_player_ids = started_game_player_ids(slate) & players.keys()
        started_games = sorted({
            players[player_id].game
            for player_id in started_player_ids
        })
        locked_after_kickoff = locked_ids & started_player_ids
        if locked_after_kickoff:
            names = ", ".join(sorted(
                players[player_id].name for player_id in locked_after_kickoff
            ))
            raise RuntimeError(
                f"A locked player's game has already started: {names}. "
                "Fresh lineups cannot include players from locked games."
            )
        if started_player_ids and len(started_player_ids) == len(players):
            raise RuntimeError(
                "Every game on this slate has already started, so a new legal "
                "lineup cannot be generated."
            )
        if started_player_ids:
            generation_warning = add_generation_warning(
                generation_warning,
                f"Players from {len(started_games)} started game(s) were removed "
                "from this fresh-lineup build."
            )
        live_excluded |= started_player_ids
        newly_unsafe_locks = locked_ids & live_excluded
        if newly_unsafe_locks:
            names = ", ".join(sorted(players[player_id].name for player_id in newly_unsafe_locks))
            raise RuntimeError(
                f"The latest player news flagged a locked player: {names}. Refresh and review the player pool."
            )
        newly_unsafe_required = required_once_ids & live_excluded
        if newly_unsafe_required:
            names = ", ".join(sorted(
                players[player_id].name for player_id in newly_unsafe_required
            ))
            raise RuntimeError(
                "A player marked for portfolio exposure is no longer eligible: "
                f"{names}. Remove that requirement or refresh the player pool."
            )
        effective_excluded_ids = excluded_ids | live_excluded
        live_risk_ids = suggest_max_once_player_ids(
            slate, tuple(projections), live_context
        ) & players.keys()
        live_limited = live_risk_ids
        cfb_fragile_ids = (
            live_risk_ids | frozenset(
                item.platform_id
                for item in opportunity_assessments
                if item.tier == "Fragile"
                and players.get(item.platform_id) is not None
                and players[item.platform_id].primary_position == Position.QB
            )
            if slate.sport == Sport.CFB
            and slate.contest_format == ContestFormat.CLASSIC
            else frozenset()
        )
        nfl_classic_downside_ids = suggest_nfl_classic_downside_player_ids(
            slate, tuple(projections), opportunity_assessments
        ) & players.keys()
        live_exposure_limits = suggest_player_exposure_limits(
            slate, tuple(projections), live_context, opportunity_assessments
        )
        secondary_role_ids = suggest_secondary_role_player_ids(
            slate, live_context
        ) - locked_ids - effective_excluded_ids
        supported_same_team_running_back_ids = frozenset(
            item.platform_id
            for item in opportunity_assessments
            if item.tier in {"Strong", "Usable"}
            and players.get(item.platform_id) is not None
            and players[item.platform_id].primary_position == Position.RB
        )
        if (
            slate.sport == Sport.CFB
            and slate.contest_format == ContestFormat.CLASSIC
        ) or (
            slate.sport == Sport.NFL
            and slate.contest_format == ContestFormat.SINGLE_GAME
        ):
            # CFB uses a lineup-level fragile-player allowance. NFL Showdown's
            # normal 67% portfolio exposure plus its one-fragile-player lineup
            # limit already controls these risks; applying Max once as well
            # overconstrains FanDuel's six roster slots.
            live_limited = frozenset()
        effective_limited_ids = (
            limited_ids | live_limited
        ) - locked_ids - effective_excluded_ids
        effective_exposure_limits = tuple(sorted(
            (player_id, limit)
            for player_id, limit in live_exposure_limits.items()
            if player_id not in locked_ids
            and player_id not in effective_excluded_ids
            and player_id not in effective_limited_ids
        ))
        effective_player_exposure = maximum_player_exposure
        if (
            slate.sport == Sport.CFB
            and slate.contest_format == ContestFormat.CLASSIC
            and lineup_count == 2
            and maximum_player_exposure < 1
        ):
            # A fractional cap cannot express two-of-two exposure. Preserve
            # lineup uniqueness, but allow a trusted core to appear in both
            # entries instead of forcing two completely disjoint portfolios.
            effective_player_exposure = 1.0
        effective_minimum_unique = minimum_unique
        protected_exposure_limits = effective_exposure_limits
        effective_ownership_penalty = (
            .05 if ownership_source == "uploaded" and ownership_coverage >= .75
            else .01 if slate.sport == Sport.CFB and ownership_coverage >= .75
            else .01 if (
                slate.sport == Sport.NFL
                and ownership_source == "slate-relative estimate"
                and ownership_coverage >= .75
            )
            else 0
        )
        matches = match_projections(slate, projections)
        with st.status("Optimizing portfolio…", expanded=True) as status:
            if slate.contest_format == ContestFormat.CLASSIC:
                settings = ClassicOptimizationSettings(
                    locked_player_ids=locked_ids,
                    excluded_player_ids=effective_excluded_ids,
                    limited_player_ids=effective_limited_ids,
                    player_exposure_limits=effective_exposure_limits,
                    fragile_player_ids=(
                        cfb_fragile_ids
                        if slate.sport == Sport.CFB
                        else nfl_classic_downside_ids
                    ),
                    maximum_fragile_players=(
                        recommended_cfb_maximum_fragile_players(slate.platform)
                        if slate.sport == Sport.CFB else 2
                    ),
                    minimum_fragile_player_ceiling=(
                        8 if slate.sport == Sport.CFB
                        and slate.platform == Platform.FANDUEL
                        else 6 if slate.sport == Sport.CFB else 0
                    ),
                    secondary_role_player_ids=secondary_role_ids,
                    maximum_secondary_role_players=(
                        1 if slate.sport == Sport.NFL else None
                    ),
                    secondary_role_upside_exception_ratio=.95,
                    qb_stack_size=1 if require_qb_stack else 0,
                    stack_each_quarterback=not (
                        slate.sport == Sport.CFB
                        and slate.platform == Platform.FANDUEL
                    ),
                    require_opponent_bring_back=require_qb_stack and require_bring_back,
                    ceiling_weight=.3, minimum_stack_projection=7 if require_qb_stack else 0,
                    minimum_bring_back_projection=7 if require_qb_stack and require_bring_back else 0,
                    minimum_stack_ceiling=12 if require_qb_stack else 0,
                    minimum_bring_back_ceiling=12 if require_qb_stack and require_bring_back else 0,
                    unique_primary_stacks=require_qb_stack,
                    minimum_portfolio_bring_backs=(
                        1 if slate.sport == Sport.NFL and require_qb_stack else 0
                    ),
                    ownership_penalty=effective_ownership_penalty,
                    low_owned_threshold=5,
                    maximum_low_owned_players=(
                        2
                        if slate.sport == Sport.NFL
                        and ownership_coverage >= .75
                        else None
                    ),
                    second_tight_end_minimum_projection=(
                        9 if slate.sport == Sport.NFL else 0
                    ),
                    second_tight_end_minimum_floor=(
                        4 if slate.sport == Sport.NFL else 0
                    ),
                    second_tight_end_maximum_bust_probability=(
                        .40 if slate.sport == Sport.NFL else 1
                    ),
                    require_bring_back_for_four_player_team=(
                        slate.sport == Sport.NFL
                    ),
                    avoid_opposing_running_backs=(slate.sport == Sport.NFL),
                    avoid_unsupported_same_team_running_backs=(
                        slate.sport == Sport.CFB
                    ),
                    supported_same_team_running_back_ids=(
                        supported_same_team_running_back_ids
                        if slate.sport == Sport.CFB else frozenset()
                    ),
                    minimum_quarterbacks=minimum_classic_quarterbacks,
                )
                use_tuned_3max = (
                    slate.sport != Sport.CFB
                    and lineup_count == 3 and minimum_unique == 3
                    and maximum_player_exposure == .67 and maximum_qb_exposure == .67
                    and maximum_dst_exposure == .34 and include_ceiling_lineup
                    and require_qb_stack
                )
                def generate_classic(active_settings):
                    classic_candidate_diagnostics.clear()
                    return (
                        generate_classic_3max_portfolio(
                            slate, matches, active_settings,
                            minimum_fallback_projection_ratio=.80,
                            candidate_diagnostics=classic_candidate_diagnostics,
                        )
                        if use_tuned_3max else
                        generate_classic_lineups(
                            slate, matches, lineup_count,
                            minimum_unique_players=minimum_unique,
                            settings=active_settings,
                            maximum_player_exposure=effective_player_exposure,
                            maximum_qb_exposure=maximum_qb_exposure,
                            maximum_dst_exposure=maximum_dst_exposure,
                            lineup_ceiling_weights=(
                                (
                                    (.15, .45, .85)
                                    if slate.sport == Sport.CFB and lineup_count == 3
                                    else (*([.3] * (lineup_count - 1)), .7)
                                )
                                if include_ceiling_lineup else None
                            ),
                            minimum_projection_ratio=(
                                recommended_cfb_minimum_projection_ratio(
                                    slate.platform, lineup_count
                                ) if slate.sport == Sport.CFB else 0
                            ),
                        )
                    )

                try:
                    lineups = generate_classic(settings)
                except LineupOptimizationError as exc:
                    if not getattr(exc, "fragile_filters_blocked_roster", False):
                        raise
                    status.write("Checking limited changes to the fragile-player rules")
                    for fragile_cap, fragile_ceiling in ((3, 8), (2, 6), (3, 6), (2, 0), (3, 0)):
                        fallback_settings = replace(
                            settings,
                            maximum_fragile_players=fragile_cap,
                            minimum_fragile_player_ceiling=fragile_ceiling,
                        )
                        try:
                            lineups = generate_classic(fallback_settings)
                        except LineupOptimizationError:
                            continue
                        if lineups:
                            settings = fallback_settings
                            ceiling_description = (
                                f"a {fragile_ceiling}-point minimum ceiling"
                                if fragile_ceiling else "no individual minimum ceiling"
                            )
                            generation_warning = add_generation_warning(
                                generation_warning,
                                "FanDuel’s default fragile-player filters blocked the build. "
                                f"This portfolio allows up to {fragile_cap} fragile players per "
                                f"lineup with {ceiling_description}. Review those players before entry.",
                            )
                            break
                    else:
                        raise RuntimeError(
                            "The fragile-player filters blocked the build. "
                            "None of the limited fallback settings produced a lineup."
                        ) from exc
                if slate.sport == Sport.CFB and lineups:
                    verified_ids = (
                        verified_player_context_ids(tuple(live_context))
                        | historically_verified_cfb_player_ids(tuple(projections))
                        | cfb_acknowledged_ids
                    )
                    uncertain_ids = matches.by_player_id.keys() - verified_ids
                    selected_uncertain_ids = {
                        entry.player.platform_id
                        for lineup in lineups
                        for entry in lineup.entries
                        if entry.player.platform_id in uncertain_ids
                    }
                    if selected_uncertain_ids and not selected_uncertain_ids & locked_ids:
                        status.write("Rebuilding with verified players")
                        verified_settings = replace(
                            settings,
                            excluded_player_ids=effective_excluded_ids | uncertain_ids,
                        )
                        try:
                            verified_lineups = generate_classic(verified_settings)
                        except LineupOptimizationError:
                            verified_lineups = ()
                        if verified_lineups:
                            lineups = verified_lineups
                            settings = verified_settings
                            effective_excluded_ids = settings.excluded_player_ids
                            cfb_replaced_unverified_names = tuple(sorted(
                                players[player_id].name for player_id in selected_uncertain_ids
                            ))
                if classic_candidate_diagnostics.get("projection_floor_relaxed"):
                    generation_warning = add_generation_warning(
                        generation_warning,
                        "The strict Classic projection floor could not support all "
                        "three lineups alongside the selected exposure, uniqueness, "
                        "stack, and bring-back rules. The optimizer used its "
                        "quality-penalized fallback; review the lowest-projected "
                        "lineup before entry.",
                    )
            else:
                showdown_fragile_ids = frozenset(
                    player_id
                    for player_id in live_risk_ids
                    if players[player_id].primary_position
                    in {Position.RB, Position.WR, Position.TE}
                )
                settings = SingleGameOptimizationSettings(
                    multiplier_positions=frozenset({Position.QB, Position.RB, Position.WR, Position.TE}),
                    # Avoid a brittle cutoff like Week 5's Bucky Irving projection:
                    # 19.88 multiplied ceiling, yet a winning Captain outcome.
                    minimum_multiplier_ceiling=18,
                    maximum_multiplier_bust_probability=.45,
                    minimum_quarterbacks=1,
                    minimum_quarterback_projection=5, minimum_player_projection=.1,
                    maximum_players_per_team=maximum_players_per_team,
                    maximum_kickers_and_defenses=maximum_kickers_and_defenses,
                    maximum_dst_opponents=1, require_multiplier_receiver_qb=True,
                    ceiling_weight=.3, excluded_player_ids=effective_excluded_ids,
                    limited_player_ids=effective_limited_ids,
                    fragile_player_ids=showdown_fragile_ids,
                    maximum_fragile_players=1,
                    bust_probability_penalty=.5,
                    ownership_penalty=effective_ownership_penalty,
                    locked_player_ids=locked_ids,
                    required_portfolio_player_ids=required_once_ids,
                )

                if use_workload_simulation:
                    from dfs_optimizer.services.showdown_simulation import (
                        simulate_live_showdown, simulated_player_objectives,
                    )

                    status.write("Simulating player workloads before building lineups")
                    history = st.session_state.get("historical_data_health", {})
                    if not history.get("season") or not history.get("target_week"):
                        workload_comparison = {"error": "Build historical NFL projections to use the simulation."}
                    else:
                        try:
                            workload_simulation = simulate_live_showdown(
                                slate, tuple(replace(projection, platform_id=pid)
                                             for pid, projection in matches.by_player_id.items()),
                                int(history["season"]), int(history["target_week"]),
                                effective_excluded_ids,
                            )
                            draws, fixed_players, _ = workload_simulation
                            settings = replace(settings, simulated_objectives=simulated_player_objectives(
                                draws, matches.by_player_id.keys(), fixed_players,
                            ))
                        except (OSError, ValueError, KeyError) as exc:
                            workload_comparison = {"error": str(exc)}
                            workload_simulation = None

                def run_showdown_attempt(
                    step, active_settings, *, uniqueness, player_exposure,
                    weights=None, joint=False, core_ids=frozenset(), special_settings=None,
                ):
                    def archive_settings(options):
                        return {
                            key: sorted(value) if isinstance(value, frozenset) else value
                            for key, value in asdict(options).items()
                        }

                    global_cap = max(1, math.floor(lineup_count * player_exposure))
                    multiplier_cap = (
                        1 if joint else max(1, math.floor(lineup_count * maximum_multiplier_exposure))
                    )
                    specific_caps = {
                        player_id: max(1, math.floor(lineup_count * fraction))
                        for player_id, fraction in active_settings.player_exposure_limits
                    }
                    eligible_ids = matches.by_player_id.keys() - active_settings.excluded_player_ids
                    caps = {}
                    for player_id in sorted(eligible_ids):
                        if player_id in active_settings.limited_player_ids:
                            cap = 1
                        elif player_id in active_settings.locked_player_ids or player_id in core_ids:
                            cap = lineup_count
                        else:
                            cap = global_cap
                        caps[player_id] = cap if joint else min(cap, specific_caps.get(player_id, cap))
                    joint_options = {
                        "candidate_count": 24,
                        "maximum_median_spread": 15.0,
                        "minimum_p90_ratio": .80,
                    } if joint else None
                    attempt = {
                        "step": step,
                        "selector": "joint" if joint else "sequential",
                        "requested_lineups": lineup_count,
                        "minimum_unique_players": uniqueness,
                        "maximum_player_exposure": player_exposure,
                        "maximum_multiplier_exposure": maximum_multiplier_exposure,
                        "maximum_multiplier_appearances": multiplier_cap,
                        "maximum_player_appearances_by_id": caps,
                        "universal_core_player_ids": sorted(core_ids),
                        "lineup_ceiling_weights": weights,
                        "joint_options": joint_options,
                        "settings": archive_settings(active_settings),
                        "special_teams_settings": (
                            archive_settings(special_settings) if special_settings is not None else None
                        ),
                    }
                    showdown_attempts.append(attempt)
                    try:
                        if joint:
                            attempt["candidate_diagnostics_index"] = len(showdown_candidate_diagnostics)
                            result = generate_single_game_3max_portfolio(
                                slate, matches, active_settings, minimum_unique_players=uniqueness,
                                universal_core_player_ids=core_ids,
                                special_teams_settings=special_settings,
                                candidate_diagnostics=showdown_candidate_diagnostics,
                                **joint_options,
                            )
                        else:
                            result = generate_single_game_lineups(
                                slate, matches, lineup_count, minimum_unique_players=uniqueness,
                                maximum_player_exposure=player_exposure,
                                maximum_multiplier_exposure=maximum_multiplier_exposure,
                                settings=active_settings, lineup_ceiling_weights=weights,
                            )
                    except LineupOptimizationError as exc:
                        attempt.update(status="failed", generated_lineups=0, error=str(exc))
                        raise
                    attempt.update(
                        status="complete" if len(result) == lineup_count else "partial",
                        generated_lineups=len(result),
                    )
                    return result

                showdown_ceiling_weights = (
                    (*([.3] * (lineup_count - 1)), .7) if include_ceiling_lineup else None
                )
                use_tuned_3max = (
                    lineup_count == 3 and minimum_unique == 2
                    and maximum_player_exposure == .67
                    and maximum_multiplier_exposure == .34 and include_ceiling_lineup
                    and maximum_players_per_team
                    == DEFAULT_SHOWDOWN_MAX_PLAYERS_PER_TEAM
                    and maximum_kickers_and_defenses
                    == DEFAULT_SHOWDOWN_MAX_KICKERS_AND_DEFENSES
                )
                if use_tuned_3max:
                    # Weekday alone is not a scoring signal: since 2015,
                    # short-rest Thursday games have scored almost identically
                    # to the rest of the league after accounting for the market
                    # total. A genuinely low total is direct, slate-specific
                    # evidence for preserving one K/DST-heavy candidate even
                    # when the weather is benign.
                    special_teams_environment = (
                        supports_showdown_special_teams_scenario(weekly_context)
                    )
                    special_teams_settings = (
                        replace(
                            settings,
                            multiplier_positions=frozenset({
                                Position.QB, Position.RB, Position.WR,
                                Position.TE, Position.K, Position.DST,
                            }),
                            minimum_multiplier_ceiling=12,
                            minimum_kickers_and_defenses=2,
                            minimum_salary_remaining=(
                                3_000 if slate.platform == Platform.FANDUEL else 2_500
                            ),
                            maximum_dst_opponents=2,
                            require_multiplier_receiver_qb=False,
                            ceiling_weight=.55,
                        )
                        if special_teams_environment else None
                    )
                    trusted_core_ids = trusted_showdown_core_ids(
                        slate,
                        tuple(projections),
                        tuple(live_context),
                        opportunity_assessments,
                    )
                    try:
                        lineups = run_showdown_attempt(
                            "joint_requested_uniqueness", settings,
                            uniqueness=minimum_unique, player_exposure=maximum_player_exposure,
                            joint=True, core_ids=trusted_core_ids, special_settings=special_teams_settings,
                        )
                    except LineupOptimizationError:
                        # FanDuel's six-slot format needs 18 appearances across
                        # three lineups. A universal 2-of-3 cap can leave the
                        # strongest joint portfolio infeasible even when a few
                        # verified starters are safe universal cores. Relax
                        # only those players before sacrificing uniqueness or
                        # falling back to order-dependent sequential builds.
                        try:
                            lineups = run_showdown_attempt(
                                "joint_one_player_uniqueness", settings,
                                uniqueness=1, player_exposure=maximum_player_exposure,
                                joint=True, core_ids=trusted_core_ids, special_settings=special_teams_settings,
                            )
                            effective_minimum_unique = 1
                            generation_warning = add_generation_warning(generation_warning, (
                                "The joint selector used one-player uniqueness and allowed only "
                                "the strongest verified core players in all three lineups. Other "
                                "players remain capped at two appearances."
                            ))
                        except LineupOptimizationError:
                            lineups = run_showdown_attempt(
                                "sequential_after_joint_failure", settings,
                                uniqueness=minimum_unique, player_exposure=maximum_player_exposure,
                                weights=showdown_ceiling_weights,
                            )
                            generation_warning = add_generation_warning(generation_warning, (
                                "The joint Showdown selector could not form a portfolio. These "
                                "lineups preserve your exposure, uniqueness, player-pool, and "
                                "Captain/MVP limits, but were generated sequentially instead."
                            ))
                else:
                    lineups = run_showdown_attempt(
                        "sequential_requested_settings", settings,
                        uniqueness=minimum_unique, player_exposure=maximum_player_exposure,
                        weights=showdown_ceiling_weights,
                    )
                if len(lineups) != lineup_count and effective_minimum_unique > 1:
                    effective_minimum_unique = 1
                    lineups = run_showdown_attempt(
                        "sequential_one_player_uniqueness",
                        replace(settings, limited_player_ids=effective_limited_ids),
                        uniqueness=effective_minimum_unique,
                        player_exposure=maximum_player_exposure, weights=showdown_ceiling_weights,
                    )
                    if len(lineups) == lineup_count:
                        generation_warning = add_generation_warning(generation_warning, (
                            "The requested Showdown uniqueness was infeasible, so the portfolio "
                            "uses one-player uniqueness. Player exposure, Max once, and distinct "
                            "Captain/MVP limits are still enforced."
                        ))
                if len(lineups) != lineup_count and effective_limited_ids:
                    effective_limited_ids = frozenset()
                    lineups = run_showdown_attempt(
                        "sequential_without_max_once",
                        replace(settings, limited_player_ids=frozenset()),
                        uniqueness=effective_minimum_unique,
                        player_exposure=maximum_player_exposure, weights=showdown_ceiling_weights,
                    )
                    if len(lineups) == lineup_count:
                        generation_warning = add_generation_warning(generation_warning, (
                            "The requested portfolio remained infeasible after reducing uniqueness, "
                            "so Max once caps were relaxed. Player exposure and distinct "
                            "Captain/MVP limits are still enforced."
                        ))
                if (
                    len(lineups) != lineup_count
                    and effective_player_exposure < 1.0
                ):
                    # A six-slot, three-entry FanDuel portfolio needs 18 total
                    # appearances. On a small verified pool, a universal 2-of-3
                    # cap can be mathematically impossible even after reducing
                    # uniqueness and Max-once rules. Exposure is therefore the
                    # final soft constraint to relax, while Captain/MVP exposure,
                    # roster construction, exclusions, and role safeguards stay
                    # intact.
                    # Relax the global cap without turning a volatile value
                    # play into a universal core. Only players with a Strong
                    # current-opportunity grade and a non-extreme bust profile
                    # may reach all three lineups. Everyone else remains at
                    # two of three through a player-specific cap.
                    trusted_core_ids = trusted_showdown_core_ids(
                        slate,
                        tuple(projections),
                        tuple(live_context),
                        opportunity_assessments,
                    )
                    protected_exposure_limits = tuple(sorted(
                        (player_id, .67)
                        for player_id in players
                        if player_id not in trusted_core_ids
                        and player_id not in effective_limited_ids
                        and player_id not in effective_excluded_ids
                    ))
                    effective_player_exposure = 1.0
                    lineups = run_showdown_attempt(
                        "sequential_protected_core_exposure",
                        replace(
                            settings,
                            limited_player_ids=effective_limited_ids,
                            player_exposure_limits=protected_exposure_limits,
                        ),
                        uniqueness=effective_minimum_unique,
                        player_exposure=effective_player_exposure,
                        weights=showdown_ceiling_weights,
                        core_ids=trusted_core_ids,
                    )
                    if len(lineups) == lineup_count:
                        generation_warning = add_generation_warning(generation_warning, (
                            "The verified player pool could not support a universal two-of-three "
                            "exposure cap, so only high-confidence core players were allowed up "
                            "to 100%. Other players remain capped at two lineups; Captain/MVP "
                            "exposure, exclusions, role safeguards, and lineup uniqueness are "
                            "still enforced."
                        ))
            if len(lineups) != lineup_count:
                if slate.contest_format == ContestFormat.SINGLE_GAME:
                    raise RuntimeError(
                        f"Only {len(lineups)} of {lineup_count} requested lineups could satisfy "
                        "the verified player pool, roster construction, and Captain/MVP limits. "
                        "Review excluded players and multiplier eligibility."
                    )
                if slate.sport != Sport.CFB or not lineups:
                    raise RuntimeError(
                        f"Only {len(lineups)} of {lineup_count} requested lineups could satisfy these settings. "
                        "Try raising exposure or lowering uniqueness."
                    )
            if workload_simulation is not None:
                from dfs_optimizer.services.showdown_simulation import rank_simulated_portfolio

                status.write("Ranking the portfolio with the shared simulation")
                draws, fixed_players, sources = workload_simulation
                ranked, threshold, fallback = rank_simulated_portfolio(lineups, draws, fixed_players)
                original = tuple(lineups)
                lineups = tuple(row.lineup for row in ranked)
                if ceiling_lineup_number is not None:
                    ceiling_lineup_number = lineups.index(original[ceiling_lineup_number - 1]) + 1
                workload_comparison = {
                    "used_for_construction": True,
                    "threshold": threshold,
                    "fixed_projection_players": fallback,
                    "context_sources": sources,
                    "rows": [
                        {
                            "lineup": number,
                            "original_lineup": original.index(row.lineup) + 1,
                            "mean_points": round(row.mean_points, 2),
                            "p90_points": round(row.p90_points, 2),
                            "probability_reaching_threshold": row.probability_reaching_threshold,
                        }
                        for number, row in enumerate(ranked, 1)
                    ],
                }
            if slate.contest_format == ContestFormat.SINGLE_GAME and lineup_count > 1:
                quality_scenario_analysis = simulate_lineups(
                    lineups, simulations=PORTFOLIO_SELECTION_SIMULATIONS
                )
                best_p90 = max(item.p90 for item in quality_scenario_analysis)
                competitive = sum(
                    item.p90 >= best_p90 * .80
                    for item in quality_scenario_analysis
                )
                if competitive != lineup_count:
                    quality_warning = (
                        f"{competitive} of {lineup_count} lineups cleared the post-build "
                        "upside benchmark. The portfolio is valid, but review the lower-upside "
                        "lineup before entry; increasing player exposure may strengthen it at "
                        "the cost of more overlap."
                    )
                    generation_warning = add_generation_warning(
                        generation_warning, quality_warning
                    )
            if slate.sport == Sport.CFB:
                selected_player_ids = {
                    entry.player.platform_id
                    for lineup in lineups
                    for entry in lineup.entries
                }
                verified_context_ids = (
                    verified_player_context_ids(tuple(live_context))
                    | historically_verified_cfb_player_ids(tuple(projections))
                )
                unresolved_selected_ids = (
                    selected_player_ids - verified_context_ids
                )
                unacknowledged_ids = (
                    selected_player_ids
                    - verified_context_ids
                    - cfb_acknowledged_ids
                )
                st.session_state[cfb_pending_key] = tuple(sorted(
                    unresolved_selected_ids
                ))
                if unacknowledged_ids:
                    names = ", ".join(sorted(
                        players[player_id].name
                        for player_id in unacknowledged_ids
                    ))
                    raise RuntimeError(
                        "Current verification is required only for these uncertain CFB players: "
                        + names
                        + ". Confirm them in the verification panel or exclude them, then generate again. Established players with recent usage are cleared automatically."
                    )
            shadow_lineups = ()
            if slate.sport == Sport.NFL and weekly_adjustments:
                status.write("Generating no-context shadow portfolio")
                control_matches = match_projections(slate, control_projections)
                try:
                    if slate.contest_format == ContestFormat.CLASSIC:
                        shadow_lineups = (
                            generate_classic_3max_portfolio(
                                slate, control_matches, settings
                            )
                            if use_tuned_3max else
                            generate_classic_lineups(
                                slate,
                                control_matches,
                                lineup_count,
                                minimum_unique_players=effective_minimum_unique,
                                settings=settings,
                                maximum_player_exposure=effective_player_exposure,
                                maximum_qb_exposure=maximum_qb_exposure,
                                maximum_dst_exposure=maximum_dst_exposure,
                                lineup_ceiling_weights=(
                                    (*([.3] * (lineup_count - 1)), .7)
                                    if include_ceiling_lineup else None
                                ),
                            )
                        )
                    else:
                        shadow_settings = replace(
                            settings,
                            limited_player_ids=effective_limited_ids,
                            player_exposure_limits=protected_exposure_limits,
                        )
                        if use_tuned_3max:
                            control_cores = trusted_showdown_core_ids(
                                slate,
                                control_projections,
                                tuple(live_context),
                                opportunity_assessments,
                            )
                            try:
                                shadow_lineups = generate_single_game_3max_portfolio(
                                    slate,
                                    control_matches,
                                    shadow_settings,
                                    minimum_unique_players=effective_minimum_unique,
                                    universal_core_player_ids=control_cores,
                                )
                            except LineupOptimizationError:
                                shadow_lineups = ()
                        if not shadow_lineups:
                            shadow_lineups = generate_single_game_lineups(
                                slate,
                                control_matches,
                                lineup_count,
                                minimum_unique_players=effective_minimum_unique,
                                maximum_player_exposure=effective_player_exposure,
                                maximum_multiplier_exposure=maximum_multiplier_exposure,
                                settings=shadow_settings,
                                lineup_ceiling_weights=(
                                    (*([.3] * (lineup_count - 1)), .7)
                                    if include_ceiling_lineup else None
                                ),
                            )
                    if len(shadow_lineups) != lineup_count:
                        shadow_lineups = ()
                except (LineupOptimizationError, ValueError):
                    shadow_lineups = ()
            status.update(
                label="Partial portfolio ready" if len(lineups) < lineup_count else "Portfolio ready",
                state="complete",
                expanded=False,
            )
        projection_key = st.session_state.get("projection_key") or ()
        model_version = projection_key[0] if projection_key else None
        if model_version == "historical" and len(projection_key) > 1:
            model_version = projection_key[1]
        lineup_settings = {
            "strategy_version": "tournament-defaults-v8",
            "projection_model_version": model_version,
            "portfolio_mode": portfolio_label, "lineups": lineup_count,
            "generated_lineups": len(lineups),
            "cfb_replaced_unverified_players": cfb_replaced_unverified_names,
            "minimum_unique_players": effective_minimum_unique,
            "requested_minimum_unique_players": minimum_unique,
            "maximum_player_exposure": effective_player_exposure,
            "classic_candidate_diagnostics": classic_candidate_diagnostics or None,
            "showdown_candidate_diagnostics": showdown_candidate_diagnostics or None,
            "nfl_prop_adjustments": tuple({
                "player": item.player,
                "implied_points": round(item.implied_points, 3),
                "original_projection": round(item.original_projection, 3),
                "adjusted_projection": round(item.adjusted_projection, 3),
                "markets": item.markets,
            } for item in prop_adjustments),
            "locked_players": tuple(sorted(players[player_id].name for player_id in locked_ids)),
            "required_portfolio_players": tuple(sorted(
                players[player_id].name for player_id in required_once_ids
            )),
            "excluded_players": tuple(sorted(
                players[player_id].name for player_id in effective_excluded_ids
            )),
            "automatic_exclusion_suggestions": tuple(sorted(
                players[player_id].name
                for player_id in (
                    (suggested_excluded | live_excluded) & effective_excluded_ids
                )
            )),
            "cfb_game_lines_source": (
                st.session_state.get("cfb_lines_name")
                if slate.sport == Sport.CFB else None
            ),
            "cfb_target_week": (
                st.session_state.get("cfb_target_week")
                if slate.sport == Sport.CFB else None
            ),
            "cfb_usage_adjustments": (
                tuple({
                    "platform_id": item.platform_id,
                    "player": item.player,
                    "position": item.position,
                    "usage": round(item.usage, 4),
                    "factor": item.factor,
                    "reason": item.reason,
                } for item in st.session_state.get("cfb_usage_adjustments", ()))
                if slate.sport == Sport.CFB else ()
            ),
            "nfl_target_season": (
                st.session_state.get("historical_data_health", {}).get("season")
                if slate.sport == Sport.NFL else None
            ),
            "nfl_target_week": (
                st.session_state.get("historical_data_health", {}).get("target_week")
                if slate.sport == Sport.NFL else None
            ),
            "nfl_stats_through_week": (
                st.session_state.get("historical_data_health", {}).get("stats_week")
                if slate.sport == Sport.NFL else None
            ),
            "nfl_snaps_through_week": (
                st.session_state.get("historical_data_health", {}).get("snap_week")
                if slate.sport == Sport.NFL else None
            ),
            "nfl_stats_used_through_week": (
                min(
                    st.session_state.get("historical_data_health", {}).get("stats_week"),
                    st.session_state.get("historical_data_health", {}).get("target_week") - 1,
                )
                if slate.sport == Sport.NFL
                and isinstance(
                    st.session_state.get("historical_data_health", {}).get("stats_week"),
                    int,
                )
                and isinstance(
                    st.session_state.get("historical_data_health", {}).get("target_week"),
                    int,
                ) else None
            ),
            "nfl_snaps_used_through_week": (
                min(
                    st.session_state.get("historical_data_health", {}).get("snap_week"),
                    st.session_state.get("historical_data_health", {}).get("target_week") - 1,
                )
                if slate.sport == Sport.NFL
                and isinstance(
                    st.session_state.get("historical_data_health", {}).get("snap_week"),
                    int,
                )
                and isinstance(
                    st.session_state.get("historical_data_health", {}).get("target_week"),
                    int,
                ) else None
            ),
            "cfb_game_lines_team_coverage": (
                len(cfb_game_environments) / max(1, len(slate.teams))
                if slate.sport == Sport.CFB else None
            ),
            "cfb_game_lines_adjustment_cap": (
                .06 if cfb_game_environments else None
            ),
            "player_context_coverage": (
                len(verified_player_context_ids(tuple(live_context)) & players.keys())
                / max(1, len(players))
            ),
            "player_context_source": (
                st.session_state.get("player_context_source") if live_context else None
            ),
            "cfb_final_status_confirmed_at": (
                datetime.now(timezone.utc).isoformat()
                if slate.sport == Sport.CFB and cfb_context_confirmed else None
            ),
            "cfb_manually_acknowledged_players": tuple(sorted(
                players[player_id].name
                for player_id in cfb_acknowledged_ids
                if player_id in players
            )),
            "player_context_checked_at": (
                st.session_state["player_context_built_at"].isoformat()
                if st.session_state.get("player_context_built_at") else None
            ),
            "player_context": tuple(
                {
                    "player": players[item.platform_id].name,
                    "depth_chart_position": item.depth_chart_position,
                    "injury_status": item.injury_status,
                    "practice_participation": item.practice_participation,
                    "active": item.active,
                    "verified_projection": item.verified_projection,
                    "expected_role": item.expected_role,
                    "role_note": item.role_note,
                    "alignment": item.alignment,
                }
                for item in live_context
                if item.platform_id in players
            ),
            "role_adjustments": tuple(
                {
                    "player": item.player,
                    "team": item.team,
                    "position": item.position,
                    "depth_order": item.depth_order,
                    "factor": item.factor,
                    "original_projection": item.original_projection,
                    "adjusted_projection": item.adjusted_projection,
                    "reason": item.reason,
                }
                for item in role_adjustments
            ),
            "opportunity_assessments": tuple(
                {
                    "player": item.player,
                    "score": item.score,
                    "tier": item.tier,
                    "range_factor": item.range_factor,
                    "reasons": item.reasons,
                }
                for item in opportunity_assessments
            ),
            "maximum_once_players": tuple(sorted(
                players[player_id].name for player_id in effective_limited_ids
            )),
            "automatic_player_exposure_limits": tuple(
                {
                    "player": players[player_id].name,
                    "maximum_exposure": limit,
                }
                for player_id, limit in effective_exposure_limits
                if player_id in players
            ),
            "secondary_role_players": tuple(sorted(
                players[player_id].name
                for player_id in secondary_role_ids
                if player_id in players
            )),
            "maximum_secondary_role_players_per_lineup": (
                1 if slate.sport == Sport.NFL
                and slate.contest_format == ContestFormat.CLASSIC else None
            ),
            "secondary_role_upside_exception_ratio": (
                .95 if slate.sport == Sport.NFL
                and slate.contest_format == ContestFormat.CLASSIC else None
            ),
            "ceiling_lineup_number": ceiling_lineup_number,
            "experimental_showdown_workload": workload_comparison,
            "ownership_coverage": ownership_coverage,
            "ownership_source": ownership_source,
            "external_projection_source": st.session_state.get(
                "external_projection_name"
            ),
            "external_projection_matches": st.session_state.get(
                "external_projection_matches"
            ),
            "external_projection_weight": (
                .35 if st.session_state.get("external_projection_hash") else None
            ),
            "nfl_prop_players_matched": prop_matches or None,
            "nfl_prop_checked_at": (
                st.session_state["nfl_prop_checked_at"].isoformat()
                if st.session_state.get("nfl_prop_checked_at") else None
            ),
            "ownership_model_version": (
                NFL_CLASSIC_OWNERSHIP_MODEL_VERSION
                if ownership_source == "slate-relative estimate"
                and slate.sport == Sport.NFL
                and slate.contest_format == ContestFormat.CLASSIC
                else NFL_SHOWDOWN_OWNERSHIP_MODEL_VERSION
                if ownership_source == "slate-relative estimate"
                and slate.sport == Sport.NFL
                else CFB_OWNERSHIP_MODEL_VERSION
                if ownership_source == "slate-relative estimate"
                and slate.sport == Sport.CFB
                else None
            ),
            "ownership_penalty": effective_ownership_penalty,
            "duplication_model_version": DUPLICATION_MODEL_VERSION,
            "ownership_calibration": (
                {
                    "version": OWNERSHIP_CALIBRATION_VERSION,
                    "applied": ownership_calibration.applied,
                    "slate_records": ownership_calibration.slate_records,
                    "player_samples": ownership_calibration.player_samples,
                    "position_adjustments": ownership_calibration.position_adjustments,
                }
                if ownership_calibration is not None else None
            ),
            "maximum_fragile_players_per_lineup": (
                settings.maximum_fragile_players
            ),
            "minimum_fragile_player_ceiling": (
                settings.minimum_fragile_player_ceiling
                if slate.contest_format == ContestFormat.CLASSIC else 0
            ),
            "cfb_fragile_players": tuple(sorted(
                players[player_id].name
                for player_id in cfb_fragile_ids
                if player_id in players
            )),
            "nfl_classic_downside_players": tuple(sorted(
                players[player_id].name
                for player_id in nfl_classic_downside_ids
                if player_id in players
            )),
            "lineup_risk_profiles": (
                ("balanced", "upside", "ceiling")
                if slate.sport == Sport.CFB and lineup_count == 3 and include_ceiling_lineup
                else None
            ),
            "constraints_relaxed": bool(generation_warning),
        }
        if slate.contest_format == ContestFormat.CLASSIC:
            lineup_settings.update({
                "maximum_qb_exposure": maximum_qb_exposure,
                "maximum_dst_exposure": maximum_dst_exposure,
                "minimum_quarterbacks": minimum_classic_quarterbacks,
                "minimum_projection_ratio": (
                    recommended_cfb_minimum_projection_ratio(
                        slate.platform, lineup_count
                    ) if slate.sport == Sport.CFB
                    else 0
                ),
                "require_qb_stack": require_qb_stack,
                "stack_each_quarterback": not (
                    slate.sport == Sport.CFB
                    and slate.platform == Platform.FANDUEL
                ),
                "require_opponent_bring_back": require_bring_back,
                "minimum_portfolio_bring_backs": (
                    1 if slate.sport == Sport.NFL and require_qb_stack else 0
                ),
                "minimum_stack_projection": 7 if require_qb_stack else 0,
                "minimum_bring_back_projection": 7 if require_qb_stack and require_bring_back else 0,
                "low_owned_threshold": (
                    5
                    if slate.sport == Sport.NFL and ownership_coverage >= .75
                    else None
                ),
                "maximum_low_owned_players": (
                    2
                    if slate.sport == Sport.NFL and ownership_coverage >= .75
                    else None
                ),
                "second_tight_end_minimum_projection": (
                    9 if slate.sport == Sport.NFL else 0
                ),
                "second_tight_end_minimum_floor": (
                    4 if slate.sport == Sport.NFL else 0
                ),
                "second_tight_end_maximum_bust_probability": (
                    .40 if slate.sport == Sport.NFL else 1
                ),
                "require_bring_back_for_four_player_team": (
                    slate.sport == Sport.NFL
                ),
                "avoid_opposing_running_backs": slate.sport == Sport.NFL,
                "avoid_unsupported_same_team_running_backs": (
                    slate.sport == Sport.CFB
                ),
                "supported_same_team_running_backs": tuple(sorted(
                    players[player_id].name
                    for player_id in supported_same_team_running_back_ids
                    if player_id in players
                )),
            })
        else:
            lineup_settings.update({
                "maximum_multiplier_exposure": maximum_multiplier_exposure,
                "maximum_players_per_team": maximum_players_per_team,
                "maximum_kickers_and_defenses": maximum_kickers_and_defenses,
                "minimum_multiplier_ceiling": 18,
                "minimum_quarterbacks": 1,
            })
        scenario_analysis = simulate_lineups(
            lineups, simulations=FINAL_REVIEW_SIMULATIONS
        )
        lineup_settings["portfolio_selection_simulations"] = (
            PORTFOLIO_SELECTION_SIMULATIONS
        )
        lineup_settings["final_review_simulations"] = FINAL_REVIEW_SIMULATIONS
        lineup_settings["scenario_analysis"] = [
            {
                "lineup_number": item.lineup_number,
                "label": item.label,
                "mean": item.mean,
                "p75": item.p75,
                "p90": item.p90,
                "top_rate": item.top_rate,
                "script_type": item.script_type,
                "focal_team": item.focal_team,
                "multiplier_player": item.multiplier_player,
                "multiplier_position": item.multiplier_position,
                "rationale": item.rationale,
            }
            for item in scenario_analysis
        ]
        lineup_settings["weekly_projection_adjustments"] = [
            {
                "platform_id": item.platform_id,
                "player": item.player,
                "factor": item.factor,
                "reasons": list(item.reasons),
            }
            for item in weekly_adjustments
        ]
        if slate.contest_format == ContestFormat.SINGLE_GAME:
            lineup_settings["minimum_portfolio_p90_ratio"] = .80
            lineup_settings["showdown_generation"] = {
                "schema_version": 1,
                "attempts": showdown_attempts,
                "selected_attempt_index": len(showdown_attempts) - 1,
                "generation_warning": generation_warning,
            }
        created_at = datetime.now(timezone.utc)
        run_id = (
            f"{created_at:%Y%m%dT%H%M%SZ}-{slate.platform.value}-"
            f"{slate.contest_format.value}-{uuid4().hex[:6]}"
        )
        resolved_label = run_label.strip() or created_at.astimezone().strftime("%a %b %-d, %-I:%M %p")
        input_snapshots = {}
        if slate.sport == Sport.NFL:
            input_snapshots["nfl-projection-stages.json"] = json.dumps({
                "schema_version": 1,
                "stages": {
                    name: [asdict(item) for item in stage]
                    for name, stage in (
                        ("saved_base", canonical_base_projections),
                        ("before_current_roles", base_projections),
                        ("after_current_roles", role_adjusted_projections),
                        ("before_weekly_context", control_projections),
                        ("after_weekly_context", weather_adjusted_projections),
                    )
                },
            }).encode()
        if snapshot := st.session_state.get("projection_input_snapshot"):
            input_snapshots[
                st.session_state.get("projection_input_snapshot_name")
                or "projection-input.csv"
            ] = snapshot
        if lines_snapshot := st.session_state.get("cfb_lines_content"):
            input_snapshots["cfb-game-lines.csv"] = lines_snapshot
        if cfb_weekly_snapshot := st.session_state.get(
            "cfb_weekly_context_snapshot"
        ):
            input_snapshots["cfb-weekly-context.json"] = cfb_weekly_snapshot
        if cfb_news_snapshot := st.session_state.get("cfb_news_snapshot"):
            input_snapshots["cfb-team-news.json"] = cfb_news_snapshot
        if cfb_usage_snapshot := st.session_state.get("cfb_usage_snapshot"):
            input_snapshots["cfb-player-usage.json"] = cfb_usage_snapshot
        if ownership_snapshot := st.session_state.get("ownership_content"):
            input_snapshots["uploaded-ownership.csv"] = ownership_snapshot
        if consensus_snapshot := st.session_state.get("external_projection_content"):
            input_snapshots["external-projections.csv"] = consensus_snapshot
        if prop_snapshot := st.session_state.get("nfl_prop_consensus"):
            input_snapshots["nfl-prop-consensus.json"] = json.dumps([
                {
                    "player": item.player,
                    "event_id": item.event_id,
                    "markets": dict(item.markets),
                }
                for item in prop_snapshot
            ], indent=2).encode()
        if live_context:
            input_snapshots["player-context.json"] = player_context_snapshot(
                tuple(live_context),
                source=st.session_state.get("player_context_source"),
                checked_at=st.session_state.get("player_context_built_at"),
            )
        if final_status_snapshot := st.session_state.get("final_status_content"):
            input_snapshots["final-status.csv"] = final_status_snapshot
        if weekly_snapshot := st.session_state.get("weekly_context_snapshot"):
            input_snapshots["weekly-context.json"] = weekly_snapshot
        if st.session_state.get("defensive_matchup_profiles"):
            input_snapshots["defensive-matchups.json"] = defensive_matchup_snapshot(
                tuple(st.session_state["defensive_matchup_profiles"]),
                tuple(st.session_state.get("defensive_matchup_adjustments", ())),
                tuple(st.session_state.get("wr_cb_matchups", ())),
            )
        if news_snapshot := st.session_state.get("nfl_news_snapshot"):
            input_snapshots["nfl-news-candidates.json"] = news_snapshot
        run_archive = build_run_archive(
            slate,
            projections,
            lineups,
            lineup_settings,
            st.session_state.get("salary_content"),
            run_id=run_id,
            run_label=resolved_label,
            created_at=created_at,
            projection_built_at=st.session_state.get("projection_built_at"),
            input_snapshots=input_snapshots,
            shadow_projections=(control_projections if shadow_lineups else None),
            shadow_lineups=shadow_lineups,
            experiment=(
                {
                    "name": "weekly-context-ab-v1",
                    "treatment": "weekly context enabled",
                    "control": "weekly projection adjustments disabled",
                    "primary_portfolio": "treatment",
                    "shadow_lineup_count": len(shadow_lineups),
                }
                if shadow_lineups else None
            ),
        )
        archive_name = (
            f"dfs-run-{slate.platform.value}-{slate.contest_format.value}.zip"
        )
        saved_run_path = None
        try:
            saved_run_path = save_run_archive(
                run_archive, slate,
                directory=st.session_state["run_directory"],
                created_at=created_at, run_id=run_id,
            )
        except OSError:
            # Hosted Streamlit filesystems may be ephemeral or read-only. The
            # in-session download below remains the durable handoff.
            pass
        st.session_state["lineups"] = lineups
        st.session_state["lineup_config_key"] = config_key
        st.session_state["lineup_settings"] = lineup_settings
        st.session_state["run_archive"] = run_archive
        st.session_state["run_archive_name"] = archive_name
        st.session_state["saved_run_path"] = str(saved_run_path) if saved_run_path else None
        st.session_state["current_run_id"] = run_id
        st.session_state["generation_warning"] = generation_warning
        st.session_state["scenario_analysis"] = scenario_analysis
        st.session_state["shadow_lineups"] = shadow_lineups
        st.session_state["shadow_projections"] = (
            control_projections if shadow_lineups else ()
        )
        st.switch_page("app_pages/results.py")
    except (ValueError, RuntimeError) as exc:
        st.error(f"Could not generate lineups: {exc}")

with st.container(horizontal=True, horizontal_alignment="distribute"):
    if st.button("Back", icon=":material/arrow_back:"):
        st.switch_page("app_pages/setup.py")
    if st.session_state.get("lineups") and st.button(
        "View current results", icon=":material/arrow_forward:"
    ):
        st.switch_page("app_pages/results.py")
