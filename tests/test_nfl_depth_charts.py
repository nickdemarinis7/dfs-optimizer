from __future__ import annotations

from dfs_optimizer.data_sources.nfl_depth_charts import (
    NFLDepthChartEntry,
    parse_nfl_receiver_depth_charts,
)
from dfs_optimizer.models import ContestFormat, Platform, Player, Position, Slate, Sport
from dfs_optimizer.services.player_context import match_ourlads_nfl_receiver_context


def test_parses_all_team_lwr_rwr_and_slot_rows() -> None:
    content = """
    <table>
      <tr><td>CHI</td><td>LWR</td><td>15</td><td>Odunze, Rome 24/1</td><td>9</td><td>Walker, Jahdae CF25</td></tr>
      <tr><td>CHI</td><td>RWR</td><td>10</td><td>Burden III, Luther 25/2</td></tr>
      <tr><td>CHI</td><td>SWR</td><td>14</td><td>RAYMOND, KALIF U/Det</td></tr>
    </table>
    """

    entries = parse_nfl_receiver_depth_charts(content)

    assert [(item.name, item.position, item.depth) for item in entries] == [
        ("Rome Odunze", "LWR", 1),
        ("Jahdae Walker", "LWR", 2),
        ("Luther Burden III", "RWR", 1),
        ("KALIF RAYMOND", "SWR", 1),
    ]


def test_matches_alignment_and_depth_to_salary_receiver() -> None:
    slate = Slate(
        Platform.DRAFTKINGS,
        ContestFormat.SINGLE_GAME,
        (Player("burden", "Luther Burden III", Position.WR, (Position.WR,),
                7200, "CHI", "DET", "CHI@DET"),),
        "salary.csv",
        Sport.NFL,
    )

    contexts = match_ourlads_nfl_receiver_context(
        slate,
        (NFLDepthChartEntry("CHI", "Luther Burden III", "RWR", 1),),
    )

    assert contexts[0].depth_chart_position == 1
    assert contexts[0].alignment == "RIGHT"
    assert contexts[0].role_note == "Ourlads RWR depth role"


def test_parses_and_blocks_practice_squad_skill_players() -> None:
    content = """
    <table>
      <tr><td colspan="12">Practice Squad - Houston Texans</td></tr>
      <tr><td>HOU</td><td>WR</td><td>82</td><td>Bond, Lewis 26/6</td>
          <td>31</td><td>Pitsenberger, Joshua CF26</td></tr>
      <tr><td colspan="12">Practice Squad - Indianapolis Colts</td></tr>
      <tr><td>IND</td><td>RB</td><td>36</td><td>Booth, Davon SF26</td></tr>
    </table>
    """
    entries = parse_nfl_receiver_depth_charts(content)
    assert {item.name for item in entries} == {
        "Lewis Bond", "Joshua Pitsenberger", "Davon Booth",
    }
    assert all(item.practice_squad for item in entries)
    slate = Slate(
        Platform.DRAFTKINGS,
        ContestFormat.SINGLE_GAME,
        (
            Player("bond", "Lewis Bond", Position.WR, (Position.WR,),
                   200, "HOU", "IND", "IND@HOU"),
            Player("booth", "Davon Booth", Position.RB, (Position.RB,),
                   200, "IND", "HOU", "IND@HOU"),
        ),
        "salary.csv",
        Sport.NFL,
    )

    contexts = match_ourlads_nfl_receiver_context(slate, entries)

    assert {item.platform_id for item in contexts} == {"bond", "booth"}
    assert all(item.active is False for item in contexts)
    assert all(item.depth_chart_position == 99 for item in contexts)
    assert all(item.role_note == "Ourlads practice squad" for item in contexts)
