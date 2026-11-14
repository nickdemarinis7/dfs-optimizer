from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import unittest

from dfs_optimizer.importers import import_salary_csv
from dfs_optimizer.models import ContestFormat, Platform, Sport
from dfs_optimizer.projections import build_platform_average_projections
from dfs_optimizer.services.ownership import (
    calibrate_estimated_ownership,
    estimate_nfl_classic_ownership,
    estimate_nfl_showdown_ownership,
)


ROOT = Path(__file__).resolve().parents[1]


def make_single_game_slate(platform: Platform):
    path = (
        ROOT / "samples" / "DKSalaries (1).csv"
        if platform == Platform.DRAFTKINGS
        else next((ROOT / "samples").glob("*134921-players-list.csv"))
    )
    slate = import_salary_csv(path)
    return slate, build_platform_average_projections(slate)


class NFLOwnershipEstimateTests(unittest.TestCase):
    def test_calibration_never_crosses_platform_or_format(self) -> None:
        slate, projections = make_single_game_slate(Platform.DRAFTKINGS)
        estimated = estimate_nfl_showdown_ownership(slate, projections)
        rows = tuple({
            "position": "WR", "projected_ownership": 20,
            "actual_ownership": 30,
        } for _ in range(24))
        records = (
            {"platform": "fanduel", "sport": "nfl",
             "contest_format": "single_game", "player_calibration": rows},
            {"platform": "draftkings", "sport": "nfl",
             "contest_format": "classic", "player_calibration": rows},
        )

        unchanged, report = calibrate_estimated_ownership(
            slate, estimated, records
        )

        self.assertFalse(report.applied)
        self.assertEqual(report.slate_records, 0)
        self.assertEqual(unchanged, estimated)

    def test_calibration_waits_for_samples_and_preserves_roster_total(self) -> None:
        slate, projections = make_single_game_slate(Platform.DRAFTKINGS)
        estimated = estimate_nfl_showdown_ownership(slate, projections)
        rows = tuple({
            "position": "WR", "projected_ownership": 20,
            "actual_ownership": 30,
        } for _ in range(24))
        records = ({
            "platform": "draftkings", "sport": "nfl",
            "contest_format": "single_game", "player_calibration": rows,
        },)

        calibrated, report = calibrate_estimated_ownership(
            slate, estimated, records
        )

        self.assertTrue(report.applied)
        self.assertEqual(report.player_samples, 24)
        self.assertAlmostEqual(
            sum(item.projected_ownership or 0 for item in calibrated), 600,
            delta=.15,
        )

    def test_scales_classic_estimates_to_nine_roster_slots(self) -> None:
        slate = import_salary_csv(next((ROOT / "samples").glob("*134747-players-list.csv")))
        projections = build_platform_average_projections(slate)

        estimated = estimate_nfl_classic_ownership(slate, projections)

        self.assertAlmostEqual(
            sum(item.projected_ownership or 0 for item in estimated), 900, places=1
        )
        self.assertTrue(all(
            0 <= (item.projected_ownership or 0) <= 45 for item in estimated
        ))
        self.assertGreater(
            max(estimated, key=lambda item: item.projected_points).projected_ownership,
            min(estimated, key=lambda item: item.projected_points).projected_ownership,
        )

    def test_scales_showdown_estimates_to_six_roster_slots(self) -> None:
        slate, projections = make_single_game_slate(Platform.DRAFTKINGS)

        estimated = estimate_nfl_showdown_ownership(slate, projections)

        self.assertAlmostEqual(
            sum(item.projected_ownership or 0 for item in estimated),
            600,
            places=1,
        )
        self.assertTrue(all(
            0 <= (item.projected_ownership or 0) <= 85 for item in estimated
        ))
        highest_projection = max(estimated, key=lambda item: item.projected_points)
        lowest_projection = min(estimated, key=lambda item: item.projected_points)
        self.assertGreater(
            highest_projection.projected_ownership,
            lowest_projection.projected_ownership,
        )

    def test_does_not_overwrite_uploaded_ownership(self) -> None:
        slate, projections = make_single_game_slate(Platform.FANDUEL)
        uploaded = tuple(
            replace(item, projected_ownership=12.5) for item in projections
        )

        self.assertEqual(
            estimate_nfl_showdown_ownership(slate, uploaded),
            uploaded,
        )

    def test_fills_missing_showdown_ownership_without_overwriting_upload(self) -> None:
        slate, projections = make_single_game_slate(Platform.FANDUEL)
        partially_uploaded = tuple(
            replace(item, projected_ownership=25.0 if index == 0 else None)
            for index, item in enumerate(projections)
        )

        estimated = estimate_nfl_showdown_ownership(slate, partially_uploaded)

        self.assertEqual(estimated[0].projected_ownership, 25.0)
        self.assertTrue(all(item.projected_ownership is not None for item in estimated))
        self.assertAlmostEqual(
            sum(item.projected_ownership or 0 for item in estimated), 600, places=1
        )

    def test_fills_missing_classic_ownership_without_overwriting_upload(self) -> None:
        slate = import_salary_csv(next((ROOT / "samples").glob("*134747-players-list.csv")))
        projections = build_platform_average_projections(slate)
        partially_uploaded = tuple(
            replace(item, projected_ownership=30.0 if index == 0 else None)
            for index, item in enumerate(projections)
        )

        estimated = estimate_nfl_classic_ownership(slate, partially_uploaded)

        self.assertEqual(estimated[0].projected_ownership, 30.0)
        self.assertTrue(all(item.projected_ownership is not None for item in estimated))
        self.assertAlmostEqual(
            sum(item.projected_ownership or 0 for item in estimated), 900, places=1
        )

    def test_does_not_estimate_non_nfl_or_classic_slates(self) -> None:
        slate, projections = make_single_game_slate(Platform.DRAFTKINGS)
        classic = replace(slate, contest_format=ContestFormat.CLASSIC)
        cfb = replace(slate, sport=Sport.CFB)

        self.assertEqual(
            estimate_nfl_showdown_ownership(classic, projections), projections
        )
        self.assertEqual(
            estimate_nfl_showdown_ownership(cfb, projections), projections
        )


if __name__ == "__main__":
    unittest.main()
