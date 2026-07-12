"""백테스트 — 라이브와 동일한 on_bar/on_price 로 캔들을 재생(cadence 불변식 유지).

체결 모델(현실화):
  - **진입**: 봉 마감(on_bar) 신호 → 그 봉 종가에 체결(+슬리피지 불리).
  - **청산**: 다음 봉부터 봉내 경로(시가→저가→고가→종가)를 on_price 에 순서대로 먹여
    손절/익절/트레일링이 봉 안에서 터지는 지점에 체결. 저가를 먼저 밟는다고 가정(보수적:
    한 봉에서 손절·익절이 모두 가능하면 손절 우선).
  - 왕복 수수료(fee) + 슬리피지(slippage_bps) 반영.
  - 포지션 사이징: 'fixed'(자본 전액) | 'risk'(ATR 손절폭 기준 자본의 risk_pct 만 리스크).

⚠️ 한계: 단일 종목·단일 포지션·롱온리. 유동성/부분체결/호가큐는 모델링하지 않는다.
백테스트는 로직 검증·파라미터 탐색용이며 라이브 성과를 보장하지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import metrics
from .bars import Bar
from .strategy import BarStrategy


@dataclass
class Trade:
    entry: float
    exit: float
    ret: float        # 자본 대비 순수익률(사이징·수수료 반영)
    gross: float      # 가격 총수익률(entry→exit)
    reason: str
    bars_held: int


@dataclass
class BacktestResult:
    trades: list[Trade]
    equity_curve: list[float]
    stats: metrics.PerfStats


def _intrabar_path(bar: Bar) -> list[float]:
    """봉내 가격 경로(롱 보수적): 시가 → 저가 → 고가 → 종가."""
    return [bar.open, bar.low, bar.high, bar.close]


def _position_fraction(sizing: str, risk_pct: float, entry: float, atr: float, sl_k: float) -> float:
    """진입 시 자본 대비 투입 비중(0..1). risk 모드는 손절폭으로 자본의 risk_pct 만 리스크에 노출."""
    if sizing != "risk" or risk_pct <= 0:
        return 1.0
    stop_dist = sl_k * atr
    if stop_dist <= 0 or entry <= 0:
        return 1.0
    return max(0.0, min(1.0, risk_pct / (stop_dist / entry)))


def simulate(
    bars: list[Bar], strategy: BarStrategy, *, symbol: str = "BT", lot: int = 1,
    fee: float = 0.00015, slippage_bps: float = 0.0, sizing: str = "fixed",
    risk_pct: float = 0.0, interval: str = "1m",
) -> BacktestResult:
    """OHLC 봉 리스트를 전략에 재생해 롱온리 매매를 시뮬레이션한다."""
    slip = slippage_bps / 1e4
    equity = 1.0
    curve: list[float] = []
    trades: list[Trade] = []
    held = 0
    entry_px = 0.0
    entry_frac = 1.0
    entry_bar = 0
    held_bar_count = 0

    for i, bar in enumerate(bars):
        # (A) 보유 중이면 이 봉 경로로 청산 평가 — 지표는 직전 봉 기준(라이브와 동일).
        if held > 0:
            for px in _intrabar_path(bar):
                sigs = strategy.on_price(symbol, px, held)
                if sigs and sigs[0].side == "SELL":
                    exit_px = px * (1 - slip)              # 매도 슬리피지 불리
                    gross = exit_px / entry_px - 1
                    ret = entry_frac * (gross - 2 * fee)   # 왕복 수수료
                    equity *= 1 + ret
                    trades.append(Trade(entry_px, exit_px, ret, gross, sigs[0].reason, i - entry_bar))
                    held = 0
                    break

        # (B) 봉 마감: 지표 갱신 + (무포지션→진입 평가 / 보유→hold_bars 증가).
        for sig in strategy.on_bar(symbol, bar, held):
            if sig.side == "BUY" and held == 0:
                entry_px = bar.close * (1 + slip)          # 매수 슬리피지 불리
                st = strategy._state(symbol)
                entry_frac = _position_fraction(sizing, risk_pct, entry_px, st.atr_val or 0.0, strategy.p.sl_k)
                strategy.set_entry(symbol, entry_px)
                held = sig.quantity or lot
                entry_bar = i

        # (C) 자본곡선: 보유분은 미실현 반영(수수료 한쪽만 근사).
        if held > 0:
            curve.append(equity * (1 + entry_frac * (bar.close / entry_px - 1 - fee)))
            held_bar_count += 1
        else:
            curve.append(equity)

    stats = metrics.summarize(
        trade_returns=[t.ret for t in trades],
        equity_curve=curve or [1.0],
        ppy=metrics.periods_per_year(interval),
        exposure=held_bar_count / len(bars) if bars else 0.0,
    )
    return BacktestResult(trades, curve, stats)


def format_report(symbol: str, strategy_name: str, n_bars: int, result: BacktestResult) -> str:
    """백테스트 결과를 사람이 읽는 리포트 문자열로."""
    lines = [metrics.format_stats(f"백테스트 {symbol} · {strategy_name} · 봉 {n_bars}개", result.stats)]
    if result.trades:
        lines.append("  최근 트레이드(최대 8건):")
        for t in result.trades[-8:]:
            lines.append(f"    {t.entry:.4g} → {t.exit:.4g}  {t.ret * 100:+.2f}%  [{t.reason}] {t.bars_held}봉")
    else:
        lines.append("  (조건 충족 진입이 없었습니다 — 파라미터/기간을 조정해 보세요)")
    return "\n".join(lines)


def _result(payload):
    return payload.get("result") if isinstance(payload, dict) else payload


async def fetch_bars(client, symbol: str, interval: str, count: int) -> list[Bar]:
    """캔들을 페이지네이션으로 모아 OHLC 봉 리스트(과거→현재)로 반환."""
    raw: list[dict] = []
    before: str | None = None
    while len(raw) < count:
        res = _result(await client.get_candles(symbol, interval=interval, count=200, before=before)) or {}
        candles = res.get("candles", []) if isinstance(res, dict) else []
        if not candles:
            break
        raw += candles
        before = res.get("nextBefore") if isinstance(res, dict) else None
        if not before:
            break
    raw.sort(key=lambda c: c.get("timestamp", ""))

    def f(x):
        return float(str(x).replace(",", ""))

    bars: list[Bar] = []
    for i, c in enumerate(raw[-count:]):
        try:
            bars.append(Bar(i, f(c["openPrice"]), f(c["highPrice"]), f(c["lowPrice"]),
                            f(c["closePrice"]), f(c.get("volume", 0) or 0)))
        except (KeyError, ValueError):
            continue
    return bars
