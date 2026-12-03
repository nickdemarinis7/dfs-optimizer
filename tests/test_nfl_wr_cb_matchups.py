from __future__ import annotations

from dfs_optimizer.data_sources.nfl_wr_cb_matchups import parse_wr_cb_matchups_text


def test_parses_current_espn_shadow_row() -> None:
    text = """Wide Receiver Matchup Cheatsheet
Week 10
DET Jameson Williams R 18% 6-2 179 37% 24% 40% 268 17% 0.36 0% 0.12 S NE Christian Gonzalez L 6-2 197 39% 5% 56% 233 23% 0.51 216 20% 0.40
"""

    matchups = parse_wr_cb_matchups_text(text)

    assert len(matchups) == 1
    item = matchups[0]
    assert item.week == 10
    assert item.receiver == "Jameson Williams"
    assert item.defender == "Christian Gonzalez"
    assert item.projected_shadow is True
    assert item.receiver_right_pct == 40
    assert item.defender_left_pct == 56
    assert item.receiver_routes_run == 268
    assert item.receiver_targets_per_route == .17


def test_parses_zone_rate_when_printed_on_middle_receiver_row() -> None:
    text = """Week 10
DET Amon-Ra St. Brown S 32% 6-1 195 26% 45% 29% 257 32% 0.57 12% 0.33 NE 59% Marcus Jones S 5-8 185 21% 74% 6% 233 19% 0.49 227 17% 0.40
"""

    item = parse_wr_cb_matchups_text(text)[0]

    assert item.zone_pct == 59
    assert item.projected_shadow is False
