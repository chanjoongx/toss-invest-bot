"""파라미터 탐색 검증 — 조합 열거·정렬, 무거래 페널티."""
from __future__ import annotations

from bot.backtest import simulate
from bot.bars import Bar
from bot.optimize import _score, grid_search
from bot.strategy import StrategyParams, build_strategy


def _bars(closes):
    return [Bar(i, c, c, c, c) for i, c in enumerate(closes)]


def test_grid_search_enumerates_all_combos_sorted():
    bars = _bars([100 + (i % 5) for i in range(40)])
    grid = {"tp_k": [1.0, 2.0], "sl_k": [1.0, 1.5]}
    results = grid_search(bars, grid, base=StrategyParams(name="reversion"), interval="1m")
    assert len(results) == 4                                  # 2 × 2 조합
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)            # score 내림차순
    combos = {(r.params.tp_k, r.params.sl_k) for r in results}
    assert combos == {(1.0, 1.0), (1.0, 1.5), (2.0, 1.0), (2.0, 1.5)}


def test_score_penalizes_no_trades():
    res = simulate(_bars([100.0] * 30), build_strategy(StrategyParams()), interval="1m")
    assert res.stats.n_trades == 0
    assert _score(res) == -1e9
