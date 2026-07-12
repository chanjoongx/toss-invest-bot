"""병렬 그리드서치가 순차와 동일한 결과를 내는지(결정성·순서 보존) 검증."""
from __future__ import annotations

from bot.bars import Bar
from bot.optimize import grid_search
from bot.strategy import StrategyParams


def _bars(n):
    return [Bar(i, 100 + (i % 9), 100 + (i % 9) + 1, 100 + (i % 9) - 1, 100 + (i % 9)) for i in range(n)]


def _key(results):
    return [(r.params.tp_k, r.params.sl_k, round(r.score, 9)) for r in results]


def test_parallel_matches_sequential():
    bars = _bars(500)
    grid = {"tp_k": [1.0, 1.5, 2.0], "sl_k": [0.8, 1.0]}
    seq = grid_search(bars, grid, base=StrategyParams(name="reversion"), interval="1m", workers=1)
    par = grid_search(bars, grid, base=StrategyParams(name="reversion"), interval="1m", workers=2)
    assert len(par) == 6
    assert _key(seq) == _key(par)      # 병렬 == 순차 (결정적)
