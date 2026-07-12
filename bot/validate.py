"""강건성 검증 — 워크포워드(rolling out-of-sample) + 몬테카를로 트레이드 부트스트랩.

- **워크포워드**: 데이터를 시간순 여러 창으로 나눠, 각 창의 train(과거)에서 최적 파라미터를 고르고
  바로 뒤 test(미래)에서 성과를 측정 → OOS 성과를 이어붙여 평가. 단일 train/test 보다 과최적화에
  강하고, 창마다 성과가 들쭉날쭉하면 그 엣지는 불안정하다는 신호.
- **몬테카를로**: 트레이드 수익률 시퀀스를 복원추출(bootstrap)해 자본곡선을 재조합 → 최종수익·최대낙폭
  분포(중앙값·5%·95%)와 수익확률. '엣지가 진짜냐 순서운이냐'를 가늠한다.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .backtest import simulate
from .bars import Bar
from .metrics import PerfStats, max_drawdown, periods_per_year, summarize
from .optimize import eval_params, param_grid
from .strategy import StrategyParams, build_strategy


@dataclass
class WalkForwardResult:
    n_windows: int
    oos_stats: PerfStats
    chosen_params: list[StrategyParams]
    window_returns: list[float]


@dataclass
class MonteCarloResult:
    n_sims: int
    median_return: float
    p5_return: float
    p95_return: float
    prob_profit: float
    median_max_dd: float
    worst_max_dd: float


def _best_params(bars: list[Bar], grid: dict[str, list], base: StrategyParams,
                 symbol: str, interval: str, fee: float, slippage_bps: float,
                 workers: int | None = None) -> StrategyParams:
    """in-sample Sharpe 최대 파라미터(트레이드 없으면 배제). workers>1 이면 병렬 평가."""
    param_list = param_grid(base, grid)
    results = eval_params(param_list, [bars], symbol=symbol, interval=interval,
                          fee=fee, slippage_bps=slippage_bps, workers=workers)
    best, best_score = base, -math.inf
    for params, (res,) in zip(param_list, results, strict=True):
        score = res.stats.sharpe if res.stats.n_trades > 0 else -math.inf
        if score > best_score:
            best, best_score = params, score
    return best


def walk_forward(bars: list[Bar], grid: dict[str, list], *, base: StrategyParams | None = None,
                 symbol: str = "BT", interval: str = "1m", n_windows: int = 4,
                 fee: float = 0.00015, slippage_bps: float = 0.0,
                 workers: int | None = None, embargo: int = 0) -> WalkForwardResult | None:
    """앵커드 워크포워드 — 창마다 [0:train] 최적화 → 뒤 test 구간에서 OOS 성과."""
    base = base or StrategyParams()
    n = len(bars)
    if n_windows < 1 or n < n_windows * 10:
        return None
    seg = n // (n_windows + 1)
    if seg < 5:
        return None
    all_returns: list[float] = []
    equity: list[float] = [1.0]
    chosen: list[StrategyParams] = []
    window_rets: list[float] = []
    for i in range(1, n_windows + 1):
        # 임바고: train↔test 사이 embargo 봉을 비워 경계 누수(자기상관)를 줄임
        train = bars[: i * seg]
        test = bars[i * seg + min(embargo, seg - 1) : (i + 1) * seg]
        best = _best_params(train, grid, base, symbol, interval, fee, slippage_bps, workers)
        chosen.append(best)
        res = simulate(test, build_strategy(best), symbol=symbol, interval=interval,
                       fee=fee, slippage_bps=slippage_bps)
        window_rets.append(res.stats.total_return)
        for t in res.trades:
            all_returns.append(t.ret)
            equity.append(equity[-1] * (1 + t.ret))
    stats = summarize(trade_returns=all_returns, equity_curve=equity, ppy=periods_per_year(interval))
    return WalkForwardResult(n_windows, stats, chosen, window_rets)


def monte_carlo(trade_returns: list[float], *, n_sims: int = 1000, seed: int = 0,
                block: int = 1) -> MonteCarloResult | None:
    """트레이드 수익률을 복원추출해 자본곡선 재조합 → 최종수익·MDD 분포.
    block>1 이면 연속 블록 부트스트랩(자기상관/군집 보존 — IID 보다 정직)."""
    if not trade_returns:
        return None
    rng = random.Random(seed)
    n = len(trade_returns)
    block = max(1, min(block, n))
    finals: list[float] = []
    dds: list[float] = []
    for _ in range(n_sims):
        if block == 1:
            sample = [trade_returns[rng.randrange(n)] for _ in range(n)]
        else:
            sample = []
            while len(sample) < n:
                start = rng.randrange(n)
                sample.extend(trade_returns[start:start + block])
            sample = sample[:n]
        equity, curve = 1.0, [1.0]
        for r in sample:
            equity *= 1 + r
            curve.append(equity)
        finals.append(equity - 1)
        dd, _dur = max_drawdown(curve)
        dds.append(dd)
    finals.sort()
    dds.sort()

    def q(xs: list[float], p: float) -> float:
        return xs[min(len(xs) - 1, int(p * len(xs)))]

    return MonteCarloResult(
        n_sims=n_sims,
        median_return=q(finals, 0.5),
        p5_return=q(finals, 0.05),
        p95_return=q(finals, 0.95),
        prob_profit=sum(1 for f in finals if f > 0) / len(finals),
        median_max_dd=q(dds, 0.5),
        worst_max_dd=q(dds, 0.05),      # 5퍼센타일 = 가장 나쁜 낙폭
    )


def _pf(x: float) -> str:
    return "∞" if math.isinf(x) else f"{x:.2f}"


def format_walk_forward(symbol: str, res: WalkForwardResult) -> str:
    s = res.oos_stats
    return "\n".join([
        f"━━ 워크포워드 {symbol} · {res.n_windows}창 (out-of-sample) ━━",
        f"  OOS 종합     : 트레이드 {s.n_trades} · 승률 {s.win_rate * 100:.1f}%"
        f" · 총수익 {s.total_return * 100:+.2f}% · PF {_pf(s.profit_factor)} · MDD {s.max_drawdown * 100:.1f}%",
        "  창별 OOS 수익: " + "  ".join(f"{r * 100:+.1f}%" for r in res.window_returns),
        f"  선택 전략    : {', '.join(p.name for p in res.chosen_params)}",
    ])


def format_monte_carlo(mc: MonteCarloResult) -> str:
    return "\n".join([
        f"━━ 몬테카를로 (트레이드 {mc.n_sims}회 부트스트랩) ━━",
        f"  최종수익 분포 : 중앙값 {mc.median_return * 100:+.2f}%"
        f"   [5% {mc.p5_return * 100:+.2f}%  ·  95% {mc.p95_return * 100:+.2f}%]",
        f"  수익 확률     : {mc.prob_profit * 100:.1f}%",
        f"  최대낙폭 분포 : 중앙값 {mc.median_max_dd * 100:.2f}%  ·  최악(5%) {mc.worst_max_dd * 100:.2f}%",
    ])
