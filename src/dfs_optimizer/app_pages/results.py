from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib

import pandas as pd
import streamlit as st

from dfs_optimizer.app_ui import (
    action_guide,
    apply_platform_theme,
    compact_file_uploader,
    hero,
    optional_label,
    page_kicker,
    section_intro,
)
from dfs_optimizer.exporters import lineups_csv_text, merge_lineups_into_template
from dfs_optimizer.models import ContestFormat, Platform, Position, Sport
from dfs_optimizer.services.portfolio import analyze_portfolio
from dfs_optimizer.services.duplication import estimate_lineup_duplication_risk
from dfs_optimizer.services.preflight import preflight_lineups
from dfs_optimizer.services.run_archive import build_run_archive
from dfs_optimizer.services import scenarios as _scenarios

if "script_type" not in getattr(
    _scenarios.LineupScenarioAnalysis, "__dataclass_fields__", {}
):
    from importlib import reload

    _scenarios = reload(_scenarios)
simulate_lineups = _scenarios.simulate_lineups
FINAL_REVIEW_SIMULATIONS = _scenarios.FINAL_REVIEW_SIMULATIONS
from dfs_optimizer.services.submissions import (
    compare_submitted_rosters,
    import_submitted_rosters,
    save_submission_snapshot,
    submission_snapshot_bytes,
)


def _lineup_story(lineup, contest_format: ContestFormat) -> str:
    """Describe the lineup construction in plain language."""
    if contest_format == ContestFormat.CLASSIC:
        quarterback = next(
            (
                entry.player
                for entry in lineup.entries
                if entry.player.primary_position == Position.QB
            ),
            None,
        )
        parts = []
        if quarterback is not None:
            partners = [
                entry.player.name
                for entry in lineup.entries
                if entry.player.team == quarterback.team
                and entry.player.primary_position in {Position.WR, Position.TE}
            ]
            bring_backs = [
                entry.player.name
                for entry in lineup.entries
                if entry.player.team == quarterback.opponent
                and entry.player.primary_position in {Position.RB, Position.WR, Position.TE}
            ]
            if partners:
                parts.append(f"{quarterback.name} paired with {', '.join(partners)}")
            if bring_backs:
                parts.append(f"bring-back: {', '.join(bring_backs)}")
        tight_ends = [
            entry.player.name
            for entry in lineup.entries
            if entry.player.primary_position == Position.TE
        ]
        if len(tight_ends) > 1:
            parts.append(f"two-TE build: {', '.join(tight_ends)}")
        return " · ".join(parts) or "Balanced projection-first construction"

    multiplier = next(
        (
            entry
            for entry in lineup.entries
            if not entry.slot.upper().startswith("FLEX")
        ),
        lineup.entries[0],
    )
    team_counts = Counter(entry.player.team for entry in lineup.entries)
    split = "–".join(str(count) for _, count in team_counts.most_common())
    return f"{multiplier.slot}: {multiplier.player.name} · {split} team split"


def _display_slot(slot: str, platform: Platform, sport: Sport) -> str:
    """Use a truthful UI label without changing contest-site export headers."""
    if (
        platform == Platform.FANDUEL
        and sport == Sport.CFB
        and slot.startswith("WR")
    ):
        return slot.replace("WR", "WR/TE", 1)
    return slot


slate = st.session_state.get("slate")
projections = st.session_state.get("projections", ())
lineups = st.session_state.get("lineups", ())
if slate is not None:
    apply_platform_theme(slate.platform)
page_kicker(3, "Review")
hero("Portfolio ready.", "Review the construction and risk, then download the entry file for your contest site.")
if slate is None or not projections or not lineups:
    st.warning("Generate a portfolio on the Build lineups screen first.", icon=":material/arrow_back:")
    st.stop()

if st.session_state.get("generation_warning"):
    st.warning(st.session_state["generation_warning"], icon=":material/info:")

settings = st.session_state.get("lineup_settings", {})
workload_comparison = settings.get("experimental_showdown_workload")
if workload_comparison:
    if "error" in workload_comparison:
        st.info(f"Standard projections used. Showdown simulation was unavailable. "
                f"{workload_comparison['error']}")
    else:
        threshold = workload_comparison["threshold"]
        with st.expander("Experimental Showdown simulation"):
            if workload_comparison.get("used_for_construction"):
                st.caption("The optimizer used simulated player averages and ceilings to build this portfolio.")
            st.caption(f"Lineups are ordered by the simulated chance of reaching {threshold:.1f} points.")
            st.dataframe([
                {
                    "Lineup": row["lineup"],
                    "Previous order": row["original_lineup"],
                    "Mean": row["mean_points"],
                    "P90": row["p90_points"],
                    "Chance to reach threshold": f"{row['probability_reaching_threshold']:.1%}",
                }
                for row in workload_comparison["rows"]
            ], hide_index=True)
            sources = workload_comparison.get("context_sources")
            if sources is not None:
                st.caption("Simulation inputs · Recent weekly workloads" +
                           (" · " + " · ".join(sources) if sources else ""))
                if "Score-aware game paths" not in sources:
                    st.caption("Game paths unavailable. The simulation used recent team workloads.")
                if "Passing-down personnel" not in sources:
                    st.caption("Player-level passing-down participation was unavailable.")
            fallback = workload_comparison["fixed_projection_players"]
            if fallback:
                st.caption("Fixed projections used for " + ", ".join(fallback) + ".")

replaced_unverified_players = settings.get("cfb_replaced_unverified_players")
if replaced_unverified_players:
    st.caption(
        "Rebuilt with verified players after the first build selected "
        + ", ".join(replaced_unverified_players)
        + "."
    )
requested_lineups = int(settings.get("lineups", 3))
generated_lineups = settings.get("generated_lineups")
partial_cfb_portfolio = (
    slate.sport == Sport.CFB
    and generated_lineups == len(lineups)
    and len(lineups) < requested_lineups
)
if partial_cfb_portfolio:
    st.warning(
        f"Built {len(lineups)} of {requested_lineups} requested lineups. "
        "The optimizer stopped when it couldn’t fill the next lineup under the "
        "exposure limits, uniqueness, roster rules, and projection floor. "
        "Review the available lineups below.",
        icon=":material/info:",
    )

diagnostics = analyze_portfolio(lineups, len(projections), len(slate.players))
report = preflight_lineups(
    slate,
    projections,
    lineups,
    expected_lineups=len(lineups) if partial_cfb_portfolio else requested_lineups,
    projection_built_at=st.session_state.get("projection_built_at"),
    salary_loaded_at=st.session_state.get("salary_loaded_at"),
    player_context=tuple(st.session_state.get("player_context", ())),
    player_context_built_at=st.session_state.get("player_context_built_at"),
    prop_checked_at=st.session_state.get("nfl_prop_checked_at"),
    prop_players_matched=sum(
        bool(item.prop_market_count) for item in projections
    ),
)
selected_player_ids = {
    entry.player.platform_id for lineup in lineups for entry in lineup.entries
    if entry.player.primary_position != Position.DST
}
final_status_ids = {
    item.platform_id
    for item in st.session_state.get("final_status_context", ())
}
if final_status_ids:
    confirmed_selected = len(selected_player_ids & final_status_ids)
    st.caption(
        f"Final-status coverage · {confirmed_selected} of "
        f"{len(selected_player_ids)} selected players confirmed"
    )
audit = report.findings
stale = (
    st.session_state.get("current_config_key") is not None
    and st.session_state.get("lineup_config_key") != st.session_state.get("current_config_key")
)
cfb_confirmation_stale = False
if slate.sport == Sport.CFB:
    confirmed_value = st.session_state.get("lineup_settings", {}).get(
        "cfb_final_status_confirmed_at"
    )
    try:
        confirmed_at = datetime.fromisoformat(confirmed_value)
        if confirmed_at.tzinfo is None:
            confirmed_at = confirmed_at.replace(tzinfo=timezone.utc)
        cfb_confirmation_stale = (
            datetime.now(timezone.utc) - confirmed_at
        ).total_seconds() > 30 * 60
    except (TypeError, ValueError):
        cfb_confirmation_stale = True
blocking = stale or cfb_confirmation_stale or report.blocking
if stale:
    st.warning(
        "These results are stale because player decisions changed. Regenerate before exporting.",
        icon=":material/update:",
    )
if cfb_confirmation_stale:
    st.warning(
        "The CFB availability confirmation is missing or more than 30 minutes old. "
        "Return to Build, recheck final statuses and quarterbacks, then regenerate.",
        icon=":material/update:",
    )
strategy_relaxed = bool(
    st.session_state.get("lineup_settings", {}).get("constraints_relaxed")
)
if blocking:
    st.error(
        "Action required before download. Review the pre-submit findings below.",
        icon=":material/report:",
    )
elif strategy_relaxed:
    st.warning(
        f"Legal portfolio · {len(lineups)} lineup"
        f"{'s' if len(lineups) != 1 else ''} passed the blocking checks, "
        "but the optimizer used a documented strategy fallback. Review the "
        "notice and constructions before submission.",
        icon=":material/info:",
    )
else:
    st.success(
        f"Ready to submit · {len(lineups)} lineup{'s' if len(lineups) != 1 else ''} passed the blocking checks.",
        icon=":material/verified:",
    )
action_guide(
    1,
    "Review every lineup",
    "Tap the lineup numbers below and confirm the players, salary, and any warnings before downloading.",
)
selected_number = st.segmented_control(
    "Lineup",
    tuple(range(1, len(lineups) + 1)),
    default=1,
    format_func=lambda number: (
        "Ceiling"
        if number == st.session_state.get("lineup_settings", {}).get("ceiling_lineup_number")
        else f"Lineup {number}"
    ),
    width="stretch",
)
lineup = lineups[selected_number - 1]
scenario_analysis = st.session_state.get("scenario_analysis", ())
if len(scenario_analysis) != len(lineups):
    scenario_analysis = simulate_lineups(
        lineups, simulations=FINAL_REVIEW_SIMULATIONS
    )
    st.session_state["scenario_analysis"] = scenario_analysis
lineup_scenario = scenario_analysis[selected_number - 1]
duplication_risk = estimate_lineup_duplication_risk(
    lineup, slate.platform, slate.contest_format
)
role = (
    "Ceiling"
    if selected_number == st.session_state.get("lineup_settings", {}).get("ceiling_lineup_number")
    else f"Lineup {selected_number}"
)
ceiling = sum(
    (entry.projection.ceiling or entry.projection.projected_points)
    * getattr(entry, "point_multiplier", 1)
    for entry in lineup.entries
)
with st.container(border=True):
    st.subheader(role)
    st.badge(lineup_scenario.label, color="violet")
    st.markdown(
        f"**Construction** · {_lineup_story(lineup, slate.contest_format)}"
    )
    top_metrics = st.columns(3)
    top_metrics[0].metric("Median", f"{lineup.projected_points:.2f}")
    top_metrics[1].metric("P90", f"{lineup_scenario.p90:.2f}")
    top_metrics[2].metric("Ceiling", f"{ceiling:.2f}")
    bottom_metrics = st.columns(3)
    bottom_metrics[0].metric("Salary", f"${lineup.salary:,}")
    bottom_metrics[1].metric("Unused", f"${lineup.salary_cap - lineup.salary:,}")
    bottom_metrics[2].metric(
        "Portfolio-best rate", f"{lineup_scenario.top_rate:.1%}",
        help=(
            "How often this lineup scores highest among only the lineups in "
            "this generated portfolio. It is not a contest win probability."
        ),
    )
    st.caption(
        "Duplication pressure · "
        f"{duplication_risk.tier} ({duplication_risk.score:.0f}/100)"
        + (
            f" · {duplication_risk.average_ownership:.1f}% average estimated ownership"
            if duplication_risk.average_ownership is not None else ""
        )
        + " · relative construction proxy, not an expected duplicate count"
    )
    st.dataframe(pd.DataFrame([{
        "Slot": _display_slot(entry.slot, slate.platform, slate.sport),
        "Player": entry.player.name,
        "Position": entry.player.primary_position.value,
        "Team": entry.player.team,
        "Projection": entry.projection.projected_points
        * getattr(entry, "point_multiplier", 1),
        "Status": entry.player.status or "—",
    } for entry in lineup.entries]),
        column_config={
            "Projection": st.column_config.NumberColumn(format="%.1f"),
        },
        width="stretch", hide_index=True,
    )
    if slate.sport == Sport.CFB and slate.contest_format == ContestFormat.CLASSIC:
        fragile_names = set(
            st.session_state.get("lineup_settings", {}).get(
                "cfb_fragile_players", ()
            )
        )
        ownership = [
            entry.projection.projected_ownership
            for entry in lineup.entries
            if entry.projection.projected_ownership is not None
        ]
        risk_metrics = st.columns(3)
        risk_metrics[0].metric(
            "Est. average ownership",
            f"{sum(ownership) / len(ownership):.1f}%" if ownership else "—",
            help="Free slate-relative estimate, not reported contest ownership.",
        )
        risk_metrics[1].metric(
            "Low-owned plays",
            sum(value < 5 for value in ownership),
            help="Players estimated below 5% ownership.",
        )
        risk_metrics[2].metric(
            "Fragile roles",
            sum(entry.player.name in fragile_names for entry in lineup.entries),
            help="Players with unstable recent workload, a low floor, or elevated bust risk.",
        )

with st.container(border=True):
    section_intro(
        "Pre-submit check",
        "Resolve any blocking issue before downloading. Informational notes do not prevent export.",
        icon=":material/fact_check:",
    )
    if audit:
        for finding in audit:
            message = f"**{finding.code.replace('_', ' ').title()}**  \n{finding.message}"
            if finding.severity == "ERROR":
                st.error(message, icon=":material/error:")
            else:
                st.warning(message, icon=":material/warning:")
    else:
        st.success("No pre-submit audit findings.", icon=":material/verified:")

action_guide(
    2,
    "Download and submit",
    "Download the lineup CSV below, then upload it on DraftKings or FanDuel. A blocking warning disables downloads until it is fixed.",
)
with st.container(border=True):
    section_intro(
        "Entry files",
        "The basic CSV lists your lineups. The official-template option is best when the contest site provides an entry-edit file.",
        icon=":material/download:",
    )
    st.download_button(
        "Download lineup CSV",
        lineups_csv_text(lineups, slate.platform).encode(),
        "lineups.csv",
        "text/csv",
        disabled=blocking,
        icon=":material/download:",
        type="primary",
        width="stretch",
    )
    template = compact_file_uploader(
        "Use an official entry template",
        "Official contest-entry template",
        type="csv",
        key="official-entry-template",
        help="Optional. Add the contest site's entry-edit CSV to receive a ready-to-upload file.",
    )
    if template:
        try:
            completed = merge_lineups_into_template(lineups, slate.platform, template.getvalue())
            st.download_button("Download completed entry template", completed, "completed-entry-template.csv", "text/csv", disabled=blocking, icon=":material/download:", width="stretch")
        except (UnicodeError, ValueError) as exc:
            st.error(str(exc))
    archive = st.session_state.get("run_archive")
    if archive is None:
        archive = build_run_archive(
            slate,
            projections,
            lineups,
            st.session_state.get("lineup_settings", {}),
            salary_content=st.session_state.get("salary_content"),
        )
    st.download_button(
        "Download complete run package",
        archive,
        st.session_state.get("run_archive_name") or "dfs-run.zip",
        "application/zip",
        disabled=blocking,
        icon=":material/archive:",
        width="stretch",
    )
    saved_run_path = st.session_state.get("saved_run_path")
    if saved_run_path:
        st.caption(
            "This run is available in Run history for the current browser session. "
            "Download the complete run package for durable storage."
        )

candidate_diagnostics = st.session_state.get("lineup_settings", {}).get(
    "classic_candidate_diagnostics"
)
if candidate_diagnostics:
    with st.expander("Candidate coverage", icon=":material/troubleshoot:"):
        st.caption(
            "This checks whether the optimizer considered enough distinct cores "
            "before selecting the final three lineups."
        )
        diagnostic_columns = st.columns(3)
        diagnostic_columns[0].metric(
            "Candidates", candidate_diagnostics.get("candidate_count", 0)
        )
        diagnostic_columns[1].metric(
            "Player coverage",
            f"{candidate_diagnostics.get('player_coverage', 0):.0%}",
        )
        diagnostic_columns[2].metric(
            "QBs considered", candidate_diagnostics.get("quarterbacks_considered", 0)
        )
        absences = candidate_diagnostics.get("high_ceiling_absences", ())
        if absences:
            st.caption(
                "Highest-ceiling players absent from every candidate: "
                + ", ".join(item["player"] for item in absences)
            )

optional_label("Optional portfolio analysis")
exposure_tab, duplication_tab, simulation_tab = st.tabs([
    ":material/donut_large: Exposure",
    ":material/group_work: Duplication",
    ":material/casino: Simulations",
])
with exposure_tab:
    st.caption(
        "Exposure shows how often each player appears across your entries. "
        "High exposure means more risk is concentrated in that player."
    )
    for warning in diagnostics.warnings:
        st.warning(warning)
    counts = Counter(e.player.name for lineup in lineups for e in lineup.entries)
    st.dataframe(
        pd.DataFrame([
            {
                "Player": name,
                "Appearances": count,
                "Exposure": 100 * count / len(lineups),
            }
            for name, count in counts.most_common()
        ]),
        width="stretch",
        hide_index=True,
    )
with duplication_tab:
    st.caption(
        "Duplication pressure combines estimated player ownership and unused salary. "
        "Use it to compare your own lineups; it is not a predicted duplicate count."
    )
    st.dataframe(
        pd.DataFrame([
            {
                "Lineup": number,
                "Pressure": risk.tier,
                "Score": risk.score,
                "Average ownership": risk.average_ownership,
                "Low-owned players": risk.low_owned_players,
                "Unused salary": risk.salary_remaining,
            }
            for number, risk in (
                (
                    number,
                    estimate_lineup_duplication_risk(
                        candidate, slate.platform, slate.contest_format
                    ),
                )
                for number, candidate in enumerate(lineups, 1)
            )
        ]),
        column_config={
            "Score": st.column_config.ProgressColumn(min_value=0, max_value=100),
            "Average ownership": st.column_config.NumberColumn(format="%.1f%%"),
            "Unused salary": st.column_config.NumberColumn(format="$%d"),
        },
        hide_index=True,
        width="stretch",
    )
with simulation_tab:
    st.caption(
        "Two thousand correlated simulations estimate upside and how often each "
        "lineup leads only this generated portfolio. These rates are not full-field "
        "contest win probabilities."
    )
    st.dataframe(
        pd.DataFrame([
            {
                "Lineup": item.lineup_number,
                "Game script": item.label,
                "Mean": item.mean,
                "P75": item.p75,
                "P90": item.p90,
                "Portfolio-best rate": item.top_rate,
            }
            for item in scenario_analysis
        ]),
        column_config={
            "Mean": st.column_config.NumberColumn(format="%.2f"),
            "P75": st.column_config.NumberColumn(format="%.2f"),
            "P90": st.column_config.NumberColumn(format="%.2f"),
            "Portfolio-best rate": st.column_config.NumberColumn(
                format="percent",
                help="Best within this generated portfolio, not the full contest field.",
            ),
        },
        hide_index=True,
        width="stretch",
    )

action_guide(
    3,
    "Save what you actually entered",
    "After submitting on the contest site, upload the completed entry CSV here so later results are matched to the real rosters.",
)
with st.container(border=True):
    section_intro(
        "Final submission record",
        "This is optional but recommended. It preserves what you actually entered, including any last-minute swaps made on the contest site.",
        icon=":material/verified:",
    )
    st.caption(
        "After uploading entries to the platform, add that completed CSV here. "
        "This becomes the pre-lock source of truth and is compared with this generated run."
    )
    submitted_file = compact_file_uploader(
        "Save the entries I submitted",
        "Completed platform entry CSV",
        type="csv",
        key="final-submission-file",
        help="Optional. Add the completed platform CSV if your final entries changed after generation.",
    )
    if submitted_file is not None:
        try:
            submitted_content = submitted_file.getvalue()
            submitted_rosters = import_submitted_rosters(submitted_content, slate)
            submission_comparison = compare_submitted_rosters(submitted_rosters, lineups)
            content_hash = hashlib.sha256(submitted_content).hexdigest()
            run_id = st.session_state.get("current_run_id") or f"submission-{content_hash[:12]}"
            snapshot_key = (run_id, content_hash)
            if st.session_state.get("submission_snapshot_key") != snapshot_key:
                snapshot = submission_snapshot_bytes(
                    run_id, slate, submitted_rosters, submission_comparison
                )
                saved_submission_path = None
                try:
                    saved_submission_path = save_submission_snapshot(snapshot, run_id)
                except OSError:
                    pass
                st.session_state["submission_snapshot_key"] = snapshot_key
                st.session_state["submission_snapshot"] = snapshot
                st.session_state["saved_submission_path"] = (
                    str(saved_submission_path) if saved_submission_path else None
                )
            comparison_metrics = st.columns(3)
            comparison_metrics[0].metric("Submitted", submission_comparison.submitted_count)
            comparison_metrics[1].metric("Exact matches", submission_comparison.exact_matches)
            comparison_metrics[2].metric("Changed", submission_comparison.changed_count)
            st.dataframe(
                pd.DataFrame([
                    {"Entry": roster.lineup_number, "Final roster": roster.display}
                    for roster in submitted_rosters
                ]),
                hide_index=True,
                width="stretch",
            )
            if submission_comparison.changed_count:
                st.warning(
                    "The final submission differs from the generated portfolio. "
                    "The captured snapshot will be used as the authoritative pre-lock record."
                )
            else:
                st.success("The final submission exactly matches the generated portfolio.")
            st.download_button(
                "Download submission snapshot",
                st.session_state["submission_snapshot"],
                f"{run_id}-submission.json",
                "application/json",
                icon=":material/download:",
                width="stretch",
            )
        except (UnicodeError, ValueError) as exc:
            st.error(str(exc))

optional_label("After the contest")
if st.button("Review contest results", icon=":material/history:", width="stretch"):
    st.switch_page("app_pages/backtest.py")

if st.button("View run history", icon=":material/history_toggle_off:", width="stretch"):
    st.switch_page("app_pages/run_history.py")

if st.button("Back to player review", icon=":material/arrow_back:", width="stretch"):
    st.switch_page("app_pages/build.py")
