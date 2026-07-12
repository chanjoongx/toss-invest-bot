"""강건성 검증 테스트 — 워크포워드 구조 + 몬테카를로 결정성/분포."""
from __future__ import annotations

from bot.bars import Bar
from bot.strategy import StrategyParams
from bot.validate import monte_carlo, walk_forward


def _bars(n):
    return [Bar(i, 100 + (i % 7), 100 + (i % 7) + 1, 100 + (i % 7) - 1, 100 + (i % 7)) for i in range(n)]


def test_walk_forward_structure():
    res = walk_forward(_bars(200), {"tp_k": [1.0, 2.0], "sl_k": [1.0]},
                       base=StrategyParams(name="reversion"), n_windows=3, interval="1m")
    assert res is not None
    assert res.n_windows == 3
    assert len(res.chosen_params) == 3
    assert len(res.window_returns) == 3


def test_walk_forward_too_few_bars():
    assert walk_forward(_bars(5), {"tp_k": [1.0]}, n_windows=4) is None


def test_monte_carlo_all_positive_certain_profit():
    mc = monte_carlo([0.1, 0.2, 0.15], n_sims=500, seed=1)
    assert mc is not None
    assert mc.prob_profit == 1.0                          # 전부 양수 → 항상 이익
    assert mc.p5_return <= mc.median_return <= mc.p95_return


def test_monte_carlo_deterministic_with_seed():
    args = [0.1, -0.05, 0.2, -0.1, 0.03]
    assert monte_carlo(args, n_sims=300, seed=42) == monte_carlo(args, n_sims=300, seed=42)


def test_monte_carlo_mixed_bounds():
    mc = monte_carlo([0.1, -0.2, 0.05, -0.1], n_sims=400, seed=7)
    assert mc is not None
    assert 0.0 <= mc.prob_profit <= 1.0
    assert mc.worst_max_dd <= mc.median_max_dd <= 0.0     # 낙폭은 음수, 최악이 더 아래


def test_monte_carlo_empty_is_none():
    assert monte_carlo([], n_sims=10) is None
