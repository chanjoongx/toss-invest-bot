"""백테스터 검증 — 봉내 경로 체결(손절/익절), 수수료·슬리피지, 포지션 사이징."""
from __future__ import annotations

import pytest

from bot.backtest import simulate
from bot.bars import Bar
from bot.strategy import BarStrategy, Signal, StrategyParams


class EnterOnBar(BarStrategy):
    """지정 봉 인덱스에서 1주 진입, 청산은 기본 TP/SL 로직. ATR 을 고정해 결정적으로."""

    def __init__(self, params, enter_idx, atr=10.0):
        super().__init__(params)
        self._enter_idx = enter_idx
        self._atr = atr
        self._i = -1

    def on_bar(self, symbol, bar, held):
        self._i += 1
        st = self._state(symbol)
        st.atr_val = self._atr
        if held > 0:
            st.hold_bars += 1
            return []
        if self._i == self._enter_idx:
            return [Signal(symbol, "BUY", "MARKET", quantity=1)]
        return []


def _bars(closes, highs=None, lows=None):
    out = []
    for i, c in enumerate(closes):
        hi = c if highs is None else highs[i]
        lo = c if lows is None else lows[i]
        out.append(Bar(i, c, hi, lo, c))
    return out


def test_take_profit_trade_recorded():
    p = StrategyParams(tp_k=1.5, sl_k=1.0, trail_k=100.0, max_hold_bars=1000)  # vol=10 → TP=+15
    bars = _bars([100, 100, 105, 100], highs=[100, 100, 120, 100], lows=[100, 100, 100, 100])
    res = simulate(bars, EnterOnBar(p, enter_idx=1), symbol="X", interval="1m")
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.gross == pytest.approx(0.20)               # 100 → 120
    assert t.ret > 0 and "익절" in t.reason
    assert res.equity_curve[-1] > 1.0
    assert 0.0 < res.stats.exposure < 1.0


def test_stop_loss_trade_recorded():
    p = StrategyParams(tp_k=100.0, sl_k=1.0, trail_k=100.0, max_hold_bars=1000)  # SL=90
    bars = _bars([100, 100, 95, 100], highs=[100, 100, 95, 100], lows=[100, 100, 80, 100])
    res = simulate(bars, EnterOnBar(p, enter_idx=1), symbol="X")
    assert len(res.trades) == 1
    assert res.trades[0].gross == pytest.approx(-0.20)  # 100 → 80
    assert res.trades[0].ret < 0 and "손절" in res.trades[0].reason
    assert res.equity_curve[-1] < 1.0


def test_no_entry_gives_flat_equity():
    res = simulate(_bars([100, 101, 102, 103]), EnterOnBar(StrategyParams(), enter_idx=999), symbol="X")
    assert res.trades == []
    assert res.equity_curve == [1.0, 1.0, 1.0, 1.0]
    assert res.stats.exposure == 0.0


def test_costs_reduce_return():
    p = StrategyParams(tp_k=1.5, sl_k=1.0, trail_k=100.0, max_hold_bars=1000)
    bars = _bars([100, 100, 105, 100], highs=[100, 100, 120, 100], lows=[100, 100, 100, 100])
    clean = simulate(bars, EnterOnBar(p, 1), symbol="X")
    costly = simulate(bars, EnterOnBar(p, 1), symbol="X", fee=0.001, slippage_bps=10.0)
    assert costly.trades[0].ret < clean.trades[0].ret


def test_risk_sizing_scales_down_exposure():
    p = StrategyParams(tp_k=1.5, sl_k=1.0, trail_k=100.0, max_hold_bars=1000)
    bars = _bars([100, 100, 105, 100], highs=[100, 100, 120, 100], lows=[100, 100, 100, 100])
    fixed = simulate(bars, EnterOnBar(p, 1), symbol="X", sizing="fixed")
    risk = simulate(bars, EnterOnBar(p, 1), symbol="X", sizing="risk", risk_pct=0.01)
    # 손절폭 10% 에 자본 1% 리스크 → 비중 0.1 → 수익도 약 1/10
    assert 0 < risk.trades[0].ret < fixed.trades[0].ret
    assert risk.trades[0].ret == pytest.approx(fixed.trades[0].ret * 0.1, rel=0.05)
