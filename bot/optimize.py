"""파라미터 탐색 + 학습/검증(train/test) 분할 — 과최적화(overfitting) 인지용.

전체 봉을 시간순으로 train/test 로 나눠, train 에서 그리드서치로 파라미터를 고르고
test(미래 구간)에서 성과를 확인한다. train↔test 성과 괴리가 크면 과최적화 신호다.
(단순 in-sample 최적화의 함정을 피하기 위한 최소한의 워크포워드.)
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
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


# ── 병렬 평가 (initializer 로 봉 데이터를 워커당 1회만 전달 → 조합마다 재전송 방지) ──
_CTX: dict = {}


def _pool_init(bars_sets: list[list[Bar]], symbol: str, interval: str, fee: float, slip: float) -> None:
    _CTX["v"] = (bars_sets, symbol, interval, fee, slip)


def _pool_run(params: StrategyParams) -> list[BacktestResult]:
    bars_sets, symbol, interval, fee, slip = _CTX["v"]
    return [simulate(b, build_strategy(params), symbol=symbol, interval=interval, fee=fee, slippage_bps=slip)
            for b in bars_sets]


def eval_params(param_list: list[StrategyParams], bars_sets: list[list[Bar]], *,
                symbol: str = "BT", interval: str = "1m", fee: float = 0.00015,
                slippage_bps: float = 0.0, workers: int | None = None) -> list[list[BacktestResult]]:
    """각 params 를 여러 bars_sets 에 시뮬. workers>1 이면 프로세스 병렬(결과 순서 보존).

    큰 그리드/긴 히스토리를 멀티코어로 가속. 봉 데이터는 initializer 로 워커당 1회만 전달하고
    조합(작은 dataclass)만 map 으로 뿌려 직렬화 비용을 최소화한다. 리눅스/맥(fork)에서 특히 효과적.
    """
    if workers and workers > 1 and len(param_list) > 1:
        with ProcessPoolExecutor(max_workers=workers, initializer=_pool_init,
                                 initargs=(bars_sets, symbol, interval, fee, slippage_bps)) as ex:
            return list(ex.map(_pool_run, param_list))
    _pool_init(bars_sets, symbol, interval, fee, slippage_bps)
    return [_pool_run(p) for p in param_list]


def param_grid(base: StrategyParams, grid: dict[str, list]) -> list[StrategyParams]:
    """grid(파라미터→후보) 전조합을 StrategyParams 리스트로."""
    keys = list(grid)
    return [replace(base, **dict(zip(keys, c, strict=True))) for c in product(*(grid[k] for k in keys))]


def grid_search(
    bars: list[Bar], grid: dict[str, list], *, base: StrategyParams | None = None,
    symbol: str = "BT", interval: str = "1m", train_frac: float = 0.7,
    fee: float = 0.00015, slippage_bps: float = 0.0, workers: int | None = None,
) -> list[OptResult]:
    """grid(파라미터→후보) 전조합을 train 에서 평가하고 test 로 검증. score 내림차순 정렬."""
    base = base or StrategyParams()
    split = int(len(bars) * train_frac)
    param_list = param_grid(base, grid)
    results = eval_params(param_list, [bars[:split], bars[split:]], symbol=symbol,
                          interval=interval, fee=fee, slippage_bps=slippage_bps, workers=workers)
    out = [OptResult(p, tr, te, _score(tr)) for p, (tr, te) in zip(param_list, results, strict=True)]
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
