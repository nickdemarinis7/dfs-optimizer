from dfs_optimizer.backtesting.receiver_simulation import ReceivingRole
from dfs_optimizer.backtesting.showdown_workload import (
    GameScript,
    TeamVolume,
    TeamWorkload,
    simulate_showdown_workload,
)


def test_shared_script_preserves_paired_volumes_and_workload_budgets():
    team = TeamWorkload(
        {"starter": ReceivingRole(1, 0.4), "backup": ReceivingRole(0.8, 0.2)},
        {"starter": 2, "backup": 1},
        0.5,
        0.5,
    )
    scripts = [
        GameScript("away leads", 1, [(TeamVolume(20, 35), TeamVolume(40, 15))], team, team),
        GameScript("home leads", 1, [(TeamVolume(40, 15), TeamVolume(20, 35))], team, team),
    ]
    settings = {"inactive_away": frozenset({"starter"}), "draws": 250}
    outcomes = simulate_showdown_workload(scripts, **settings)
    assert outcomes == simulate_showdown_workload(scripts, **settings)
    assert {outcome.script for outcome in outcomes} == {"away leads", "home leads"}
    assert any(outcome.home.carries["starter"] for outcome in outcomes)
    for outcome in outcomes:
        assert (outcome.away.receiving.dropbacks, outcome.home.receiving.dropbacks) == (
            (20, 40) if outcome.script == "away leads" else (40, 20)
        )
        assert outcome.away.carries["starter"] == 0
        assert outcome.away.receiving.targets["starter"] == 0
        assert outcome.away.receiving.routes["starter"] == 0
        for side in (outcome.away, outcome.home):
            assert sum(side.carries.values()) + side.other_carries == side.rush_attempts
            assert sum(side.receiving.targets.values()) <= side.receiving.dropbacks
            assert all(count <= side.receiving.routes[player]
                       for player, count in side.receiving.targets.items())


def test_chart_roles_respect_lock_and_allocate_goal_line_carries(tmp_path):
    from datetime import datetime

    from dfs_optimizer.backtesting.rb_chart import apply_backfield_roles, load_backfield_roles

    snapshot = tmp_path / "roles.csv"
    snapshot.write_text(
        "observed_at_utc,team,lead,third_down,two_minute,goal_line\n"
        "2026-11-28T20:00:00+00:00,BAL,Lead,Passing,Passing,Lead\n"
        "2026-11-29T20:00:00+00:00,BAL,Reserve,Split,Split,Reserve\n"
    )
    roles = load_backfield_roles(snapshot, datetime.fromisoformat("2026-11-29T20:00:00+00:00"))
    team = TeamWorkload({"pass": ReceivingRole(0.8, 0.2)}, {"lead": 4, "pass": 1}, 0.5, 0.5)
    adjusted = apply_backfield_roles(
        team, roles["BAL"], {"Lead": "lead", "Passing": "pass"},
        third_down_fraction=0.2, two_minute_fraction=0.1, role_multiplier=1.5,
    )
    assert adjusted.carry_weights["lead"] == 6
    assert adjusted.goal_line_weights["lead"] == 6
    assert adjusted.receiving_roles["pass"].targets_per_route > 0.2
    volume = TeamVolume(30, 20, goal_line_attempts=4)
    script = GameScript("test", 1, [(volume, volume)], adjusted, adjusted)
    for game in simulate_showdown_workload([script], inactive_home=frozenset({"lead"}), draws=25):
        for side in (game.away, game.home):
            assert sum(side.carries.values()) + side.other_carries == 20
            assert sum(side.goal_line_carries.values()) + side.other_goal_line_carries == 4
            assert all(n <= side.carries[player] for player, n in side.goal_line_carries.items())
        assert game.home.goal_line_carries["lead"] == 0


def test_roster_adjustment_distinguishes_missing_and_zero_target_rows():
    from dfs_optimizer.services.showdown_simulation import team_inputs

    history = [
        {"game_id": str(index), "team": "LV", "attempts": "30", "sacks_suffered": "0", "carries": "20"}
        for index in range(3)
    ]
    players = {
        ("0", "LV"): {"starter": (0, 0), "backup": (3, 2)},
        ("1", "LV"): {"starter": (6, 0), "backup": (3, 2)},
        ("2", "LV"): {"backup": (12, 8)},
    }
    volumes, adjusted, _ = team_inputs(history, players, established_receiver_ids={"starter"})
    baseline_volumes, baseline, _ = team_inputs(history, players)
    assert adjusted.receiving_roles["backup"].targets_per_route == 12 / 75
    assert baseline.receiving_roles["backup"].targets_per_route == 18 / 90
    assert adjusted.carry_weights == baseline.carry_weights
    assert volumes == baseline_volumes
