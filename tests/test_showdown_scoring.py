from dfs_optimizer.backtesting.receiver_simulation import ReceivingOutcome
from dfs_optimizer.backtesting.showdown_scoring import (
    PlayerEfficiency,
    TeamEfficiency,
    rank_showdown_lineups,
    score_showdown_draws,
)
from dfs_optimizer.backtesting.showdown_workload import GameWorkloadOutcome, TeamWorkloadOutcome
from dfs_optimizer.models import Player, Platform, Position, Projection
from dfs_optimizer.optimization.single_game import OptimizedSingleGameLineup, SingleGameEntry


def test_shared_draw_scores_qb_receiver_stack_and_captain():
    offense = TeamWorkloadOutcome(ReceivingOutcome(1, {"wr": 1}, {"wr": 1}), 0, {}, 0)
    empty = TeamWorkloadOutcome(ReceivingOutcome(0, {}, {}), 0, {}, 0)
    game = GameWorkloadOutcome("test", offense, empty)
    away = TeamEfficiency("qb", {"wr": PlayerEfficiency(1, 20, 1)}, PlayerEfficiency())
    home = TeamEfficiency("opp", {}, PlayerEfficiency())

    dk, = score_showdown_draws([game], away, home, Platform.DRAFTKINGS)
    fd, = score_showdown_draws([game], away, home, Platform.FANDUEL)
    assert dk == {"qb": 4.8, "wr": 9, "opp": 0}
    assert fd["wr"] == 8.5

    wr = Player("wr", "Wide Receiver", Position.WR, (Position.WR,), 1000, "A", "B", "A@B")
    qb = Player("qb", "Quarterback", Position.QB, (Position.QB,), 1000, "A", "B", "A@B")
    wr_captain = SingleGameEntry("CPT", wr, Projection(wr.name, "A", 9), 1500, 1.5)
    qb_flex = SingleGameEntry("FLEX", qb, Projection(qb.name, "A", 4.8), 1000, 1)
    lineup = OptimizedSingleGameLineup((wr_captain, qb_flex), 2500, 18.3, 50000)
    scored, = rank_showdown_lineups([lineup], [dk], points_threshold=18)
    assert scored.mean_points == scored.p90_points == 18.3
    assert scored.probability_reaching_threshold == 1
