"""파라미터 탐색 + 학습/검증(train/test) 분할 — 과최적화(overfitting) 인지용.

전체 봉을 시간순으로 train/test 로 나눠, train 에서 그리드서치로 파라미터를 고르고
test(미래 구간)에서 성과를 확인한다. train↔test 성과 괴리가 크면 과최적화 신호다.
(단순 in-sample 최적화의 함정을 피하기 위한 최소한의 워크포워드.)
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import product

from .backtest import BacktestResult, simulate
from .bars import Bar
from .strategy import StrategyParams, build_strategy


@dataclass
class OptResult:
    params: StrategyParams
    train: BacktestResult
    test: BacktestResult
    score: float


def _score(res: BacktestResult) -> float:
    """목표함수 — Sharpe. 트레이드가 없으면 매우 낮은 점수로 선택에서 배제."""
    return res.stats.sharpe if res.stats.n_trades > 0 else -1e9


def grid_search(
    bars: list[Bar], grid: dict[str, list], *, base: StrategyParams | None = None,
    symbol: str = "BT", interval: str = "1m", train_frac: float = 0.7,
    fee: float = 0.00015, slippage_bps: float = 0.0,
) -> list[OptResult]:
    """grid(파라미터→후보) 전조합을 train 에서 평가하고 test 로 검증. score 내림차순 정렬."""
    base = base or StrategyParams()
    split = int(len(bars) * train_frac)
    train_bars, test_bars = bars[:split], bars[split:]
    keys = list(grid)
    out: list[OptResult] = []
    for combo in product(*(grid[k] for k in keys)):
        params = replace(base, **dict(zip(keys, combo, strict=True)))
        tr = simulate(train_bars, build_strategy(params), symbol=symbol, interval=interval,
                      fee=fee, slippage_bps=slippage_bps)
        te = simulate(test_bars, build_strategy(params), symbol=symbol, interval=interval,
                      fee=fee, slippage_bps=slippage_bps)
        out.append(OptResult(params, tr, te, _score(tr)))
    out.sort(key=lambda r: r.score, reverse=True)
    return out


def format_opt(results: list[OptResult], keys: list[str], top: int = 10) -> str:
    """상위 조합을 train↔test 비교표로 렌더링."""
    head = "  " + "".join(f"{k:>8}" for k in keys) + " | trSharpe  trRet | teSharpe  teRet | trades"
    lines = [f"━━ 파라미터 탐색 (train→test, 상위 {min(top, len(results))}) ━━", head]
    for r in results[:top]:
        vals = "".join(f"{getattr(r.params, k):>8}" for k in keys)
        lines.append(
            f"  {vals} | {r.train.stats.sharpe:8.2f} {r.train.stats.total_return * 100:+5.1f}% "
            f"| {r.test.stats.sharpe:8.2f} {r.test.stats.total_return * 100:+5.1f}% | {r.train.stats.n_trades:5d}"
        )
    return "\n".join(lines)
