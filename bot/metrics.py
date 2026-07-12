"""성과지표 — 자본곡선/트레이드에서 퀀트 표준 지표를 계산한다(순수 함수, 재사용 가능).

용어:
  - **자본곡선(equity curve)**: 봉마다의 계좌가치(초기=1.0 정규화). 봉단위 수익률의 원천.
  - **트레이드 수익률**: 라운드트립(진입→청산) 1건의 순수익률(수수료·슬리피지 반영).
지표는 봉단위(Sharpe·Sortino·MDD·변동성)와 트레이드단위(승률·손익비·기대값)로 나뉜다.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from itertools import pairwise

TRADING_DAYS = 252
# 정규장 하루 ≈ 6.5시간 = 390분. 1분봉의 연간 봉 수(연율화용, 근사).
_BARS_PER_YEAR = {"1m": TRADING_DAYS * 390, "1d": TRADING_DAYS}


def periods_per_year(interval: str) -> float:
    return float(_BARS_PER_YEAR.get(interval, TRADING_DAYS))


@dataclass
class PerfStats:
    n_trades: int
    win_rate: float
    total_return: float
    cagr: float
    sharpe: float
    sortino: float
    calmar: float
    volatility: float       # 연율화 표준편차
    max_drawdown: float     # 음수 (예: -0.12 = -12%)
    max_dd_duration: int    # 최대 낙폭 지속 봉 수
    profit_factor: float    # 총이익 / 총손실 (손실 0 이면 inf)
    expectancy: float       # 트레이드당 평균 수익률
    avg_win: float
    avg_loss: float
    best: float
    worst: float
    exposure: float         # 시장 노출 비중 (0..1)

    def as_dict(self) -> dict:
        return asdict(self)


def returns_from_curve(curve: list[float]) -> list[float]:
    """자본곡선 → 봉단위 수익률."""
    return [b / a - 1 if a > 0 else 0.0 for a, b in pairwise(curve)]


def max_drawdown(curve: list[float]) -> tuple[float, int]:
    """(최대낙폭(음수), 최대 낙폭 지속 봉 수). 낙폭 = 직전 고점 대비 하락률."""
    peak = -math.inf
    mdd = 0.0
    dur = max_dur = 0
    for e in curve:
        if e > peak:
            peak, dur = e, 0
        else:
            dur += 1
            max_dur = max(max_dur, dur)
        if peak > 0:
            mdd = min(mdd, e / peak - 1)
    return mdd, max_dur


def sharpe(returns: list[float], ppy: float, rf: float = 0.0) -> float:
    """연율화 Sharpe = (평균초과수익 / 표준편차) × √(연간 봉 수)."""
    if len(returns) < 2:
        return 0.0
    excess = statistics.fmean(returns) - rf / ppy
    sd = statistics.stdev(returns)
    return (excess / sd) * math.sqrt(ppy) if sd > 0 else 0.0


def sortino(returns: list[float], ppy: float, rf: float = 0.0) -> float:
    """연율화 Sortino = (평균초과수익 / 하방 표준편차) × √(연간 봉 수). 하방 없으면 0."""
    if len(returns) < 2:
        return 0.0
    excess = statistics.fmean(returns) - rf / ppy
    downside = math.sqrt(sum(r * r for r in returns if r < 0) / len(returns))
    return (excess / downside) * math.sqrt(ppy) if downside > 0 else 0.0


def cagr(curve: list[float], ppy: float) -> float:
    """연복리 성장률(로그공간, 오버플로 안전). 전손이면 -1.0, 발산 시 inf.

    주의: 1분봉을 1년으로 연율화하면 값이 폭발적으로 커진다. CAGR/Calmar 는 일봉에서 가장
    의미가 크고, 분봉에선 참고용 — 분봉 성과는 Sharpe·총수익·MDD 로 보는 편이 낫다.
    """
    if len(curve) < 2 or curve[0] <= 0:
        return 0.0
    if curve[-1] <= 0:
        return -1.0
    log_growth = math.log(curve[-1] / curve[0]) * (ppy / len(curve))
    if log_growth > 700:      # exp(700) ≈ 1e304 = double 한계 → 발산
        return math.inf
    if log_growth < -700:
        return -1.0
    return math.exp(log_growth) - 1.0


def summarize(
    *, trade_returns: list[float], equity_curve: list[float], ppy: float, exposure: float = 0.0
) -> PerfStats:
    """트레이드 수익률 + 자본곡선 → 종합 성과지표."""
    n = len(trade_returns)
    wins = [r for r in trade_returns if r > 0]
    losses = [r for r in trade_returns if r < 0]
    bar_rets = returns_from_curve(equity_curve)
    mdd, dd_dur = max_drawdown(equity_curve)
    c = cagr(equity_curve, ppy)
    total = (equity_curve[-1] / equity_curve[0] - 1) if len(equity_curve) >= 1 and equity_curve[0] > 0 else 0.0
    loss_sum = abs(sum(losses))
    return PerfStats(
        n_trades=n,
        win_rate=len(wins) / n if n else 0.0,
        total_return=total,
        cagr=c,
        sharpe=sharpe(bar_rets, ppy),
        sortino=sortino(bar_rets, ppy),
        calmar=(c / abs(mdd)) if mdd < 0 else 0.0,
        volatility=statistics.stdev(bar_rets) * math.sqrt(ppy) if len(bar_rets) >= 2 else 0.0,
        max_drawdown=mdd,
        max_dd_duration=dd_dur,
        profit_factor=(sum(wins) / loss_sum) if loss_sum > 0 else (math.inf if wins else 0.0),
        expectancy=statistics.fmean(trade_returns) if n else 0.0,
        avg_win=statistics.fmean(wins) if wins else 0.0,
        avg_loss=statistics.fmean(losses) if losses else 0.0,
        best=max(trade_returns) if trade_returns else 0.0,
        worst=min(trade_returns) if trade_returns else 0.0,
        exposure=exposure,
    )


def _pct(x: float) -> str:
    return "n/a" if not math.isfinite(x) else f"{x * 100:+.2f}%"


def _rat(x: float) -> str:
    return "∞" if math.isinf(x) else ("n/a" if math.isnan(x) else f"{x:.2f}")


def _cagr_fmt(x: float) -> str:
    # 분봉 연율화는 발산하므로 비현실적으로 큰 값(>10000%/yr)은 n/a 로 표시(cagr() docstring 참고).
    return "n/a" if (not math.isfinite(x) or abs(x) > 100) else f"{x * 100:+.2f}%"


def _calmar_fmt(x: float) -> str:
    return "n/a" if (not math.isfinite(x) or abs(x) > 1000) else f"{x:.2f}"


def format_stats(title: str, stats: PerfStats) -> str:
    """지표를 사람이 읽는 리포트 문자열로."""
    s = stats
    return "\n".join([
        f"━━ {title} ━━",
        f"  트레이드/승률   : {s.n_trades}건 / {s.win_rate * 100:.1f}%   노출 {s.exposure * 100:.1f}%",
        f"  총수익/CAGR     : {_pct(s.total_return)} / {_cagr_fmt(s.cagr)}",
        f"  Sharpe/Sortino  : {s.sharpe:.2f} / {s.sortino:.2f}   Calmar {_calmar_fmt(s.calmar)}",
        f"  변동성(연율)    : {s.volatility * 100:.1f}%",
        f"  MDD(지속)       : {s.max_drawdown * 100:.2f}% ({s.max_dd_duration}봉)",
        f"  손익비/기대값   : {_rat(s.profit_factor)} / {s.expectancy * 100:+.3f}%",
        f"  평균익/평균손   : {s.avg_win * 100:+.2f}% / {s.avg_loss * 100:+.2f}%",
        f"  최고/최악       : {s.best * 100:+.2f}% / {s.worst * 100:+.2f}%",
    ])
