from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from dfs_optimizer.backtesting import PlayerResult, evaluate_projection_rows, evaluate_projections
from dfs_optimizer.models import Platform
from dfs_optimizer.services.calibration import (
    aggregate_calibration_segments,
    aggregate_weekly_adjustment_performance,
    aggregate_winner_strategy_bands,
    calibration_excluded_player_names,
    calibration_history_bytes,
    calibration_record,
    import_calibration_records,
    list_calibration_records,
    save_calibration_record,
)
from test_classic_optimizer import make_slate


class CalibrationLedgerTests(unittest.TestCase):
    def test_combines_injury_and_automatic_prelock_calibration_exclusions(self) -> None:
        excluded = calibration_excluded_player_names(
            {"automatic_exclusion_suggestions": ("Backup QB", "Reserve TE")},
            ("Early Exit",),
        )

        self.assertEqual(
            excluded, frozenset({"Backup QB", "Reserve TE", "Early Exit"})
        )

    def test_round_trips_portable_calibration_history(self) -> None:
        records = ({
            "run_id": "run-1", "contest_format": "classic",
            "platform": "draftkings", "projection_metrics": {},
        },)

        imported = import_calibration_records(calibration_history_bytes(records))

        self.assertEqual(imported, records)

    def test_rejects_incomplete_calibration_history(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing fields"):
            import_calibration_records(b'{"run_id": "run-1"}')

    def test_aggregates_winner_strategy_bands_by_unique_lineup_count(self) -> None:
        combined = aggregate_winner_strategy_bands((
            {"winner_strategy_bands": {"Top 1%": {
                "unique_lineups": 2, "average_salary_left": 100,
                "qb_stack_rate": .5,
            }}},
            {"winner_strategy_bands": {"Top 1%": {
                "unique_lineups": 1, "average_salary_left": 400,
                "qb_stack_rate": 1,
            }}},
        ))

        self.assertEqual(combined["Top 1%"]["slates"], 2)
        self.assertEqual(combined["Top 1%"]["unique_lineups"], 3)
        self.assertEqual(combined["Top 1%"]["average_salary_left"], 200)
        self.assertAlmostEqual(combined["Top 1%"]["qb_stack_rate"], 2 / 3)

    def test_saves_and_lists_cross_slate_record(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        projections = tuple(matches.by_player_id.values())[:2]
        actuals = tuple(
            PlayerResult(item.name, "WR", 10, item.projected_points + 2)
            for item in projections
        )
        metrics = evaluate_projections(projections, actuals)
        rows = evaluate_projection_rows(projections, actuals)
        record = calibration_record(
            "run-1", slate, metrics, rows, 100, 200, ()
        )

        with tempfile.TemporaryDirectory() as folder:
            save_calibration_record(record, folder)
            saved = list_calibration_records(folder)

        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["run_id"], "run-1")
        self.assertEqual(saved[0]["sport"], "nfl")
        self.assertEqual(saved[0]["projection_metrics"]["mae"], 2)
        self.assertEqual(saved[0]["projection_metrics"]["ownership_samples"], 0)
        self.assertEqual(saved[0]["position_metrics"]["WR"]["players"], 2)
        self.assertEqual(len(saved[0]["player_calibration"]), 2)
        self.assertEqual(
            saved[0]["player_calibration"][0]["projected_points"],
            projections[0].projected_points,
        )

    def test_lists_records_from_portable_multi_slate_ledger(self) -> None:
        records = (
            {
                "run_id": "older",
                "recorded_at_utc": "2026-01-01T00:00:00+00:00",
            },
            {
                "run_id": "newer",
                "recorded_at_utc": "2026-02-01T00:00:00+00:00",
            },
        )

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "season.json"
            path.write_bytes(calibration_history_bytes(records))
            saved = list_calibration_records(folder)

        self.assertEqual(
            tuple(item["run_id"] for item in saved), ("newer", "older")
        )

    def test_records_salary_confidence_ownership_and_roi_segments(self) -> None:
        slate, matches = make_slate(Platform.DRAFTKINGS)
        source = tuple(matches.by_player_id.values())[:3]
        salary_by_id = {
            source[0].platform_id: 3000,
            source[1].platform_id: 5000,
            source[2].platform_id: 7000,
        }
        slate = replace(slate, players=tuple(
            replace(player, salary=salary_by_id.get(player.platform_id, player.salary))
            for player in slate.players
        ))
        projections = tuple(
            type(item)(
                item.name, item.team, item.projected_points,
                platform_id=item.platform_id,
                floor=item.projected_points * .7,
                ceiling=item.projected_points * 1.3,
                projected_ownership=10 + index,
                bust_probability=.15 if index == 0 else .6,
            )
            for index, item in enumerate(source)
        )
        actuals = tuple(
            PlayerResult(item.name, "WR", 12, item.projected_points - 2)
            for item in projections
        )
        metrics = evaluate_projections(projections, actuals)
        rows = evaluate_projection_rows(projections, actuals)
        record = calibration_record(
            "run-segments", slate, metrics, rows, 100, 200,
            (SimpleNamespace(rank=10, score=150),),
            entry_fee=5,
            total_winnings=12,
        )

        self.assertEqual(set(record["salary_metrics"]), {"Value", "Mid-range", "Premium"})
        self.assertEqual(record["confidence_metrics"]["High"]["players"], 1)
        self.assertEqual(record["confidence_metrics"]["Low"]["players"], 2)
        self.assertEqual(record["entry_cost"], 5)
        self.assertEqual(record["roi"], 1.4)
        self.assertEqual(record["player_calibration"][0]["salary"], 3000)
        self.assertAlmostEqual(
            record["player_calibration"][0]["value_per_thousand"],
            projections[0].projected_points / 3,
        )

    def test_aggregates_segment_totals_across_slates(self) -> None:
        records = (
            {"position_metrics": {"WR": {
                "players": 2, "absolute_error_total": 6, "error_total": 2,
                "zero_players": 1, "ownership_samples": 2,
                "ownership_absolute_error_total": 4,
                "ownership_error_total": -2,
            }}},
            {"position_metrics": {"WR": {
                "players": 1, "absolute_error_total": 6, "error_total": -6,
                "zero_players": 0, "ownership_samples": 1,
                "ownership_absolute_error_total": 2,
                "ownership_error_total": 2,
            }}},
        )

        combined = aggregate_calibration_segments(records, "position_metrics")

        self.assertEqual(combined["WR"]["mae"], 4)
        self.assertAlmostEqual(combined["WR"]["bias"], -4 / 3)
        self.assertAlmostEqual(combined["WR"]["zero_rate"], 1 / 3)
        self.assertEqual(combined["WR"]["ownership_mae"], 2)

    def test_aggregates_legacy_segment_averages(self) -> None:
        combined = aggregate_calibration_segments(({
            "position_metrics": {
                "WR": {"players": 2, "mae": 3, "bias": -1}
            }
        },), "position_metrics")

        self.assertEqual(combined["WR"]["mae"], 3)
        self.assertEqual(combined["WR"]["bias"], -1)

    def test_grades_weekly_adjustment_against_reconstructed_baseline(self) -> None:
        performance = aggregate_weekly_adjustment_performance(({
            "player_calibration": [{
                "player": "Windy QB", "projected_points": 18,
                "actual_points": 17,  # unadjusted baseline was 20
            }],
            "weekly_projection_adjustments": [{
                "player": "Windy QB", "factor": .9,
                "reasons": ["live kickoff wind 25 mph"],
            }],
        },))

        result = performance["live kickoff wind 25 mph"]
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["before_mae"], 3)
        self.assertEqual(result["after_mae"], 1)
        self.assertEqual(result["average_error_improvement"], 2)
        self.assertEqual(result["helpful_rate"], 1)


if __name__ == "__main__":
    unittest.main()
