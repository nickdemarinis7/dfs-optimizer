from dfs_optimizer.backtesting.receiver_simulation import (
    PassingScenario,
    ReceivingRole,
    simulate_receiving_opportunity,
)


def test_simulation_preserves_team_budget_and_excludes_inactives():
    roles = {"starter": ReceivingRole(1, 1), "replacement": ReceivingRole(0.75, 0.3)}
    scenario = PassingScenario(1, [25, 35], roles, 1)
    outcomes = simulate_receiving_opportunity([scenario], frozenset({"starter"}), draws=100)
    assert outcomes == simulate_receiving_opportunity(
        [scenario], frozenset({"starter"}), draws=100
    )
    assert any(outcome.targets["replacement"] for outcome in outcomes)
    for outcome in outcomes:
        assert outcome.targets["starter"] == outcome.routes["starter"] == 0
        assert sum(outcome.targets.values()) <= outcome.dropbacks
        assert 0 <= outcome.targets["replacement"] <= outcome.routes["replacement"] <= outcome.dropbacks
