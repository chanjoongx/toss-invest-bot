"""전략 검증 — 청산(TP/SL/트레일링/타임스톱) 로직과 진입 조건 술어."""
from __future__ import annotations

from bot.bars import Bar
from bot.strategy import (
    MomentumStrategy,
    ReversionStrategy,
    StrategyParams,
    build_strategy,
)


def _armed(strat, sym, entry, atr):
    """무포지션 상태에 진입가/ATR 을 심어 청산 테스트를 준비."""
    st = strat._state(sym)
    st.atr_val = atr
    strat.set_entry(sym, entry)
    return st


def test_take_profit_exit():
    strat = ReversionStrategy(StrategyParams(tp_k=1.5, sl_k=1.0, trail_k=1.2))
    _armed(strat, "X", entry=100.0, atr=10.0)      # vol = 10
    out = strat.on_price("X", 115.0, held=1)        # 100 + 1.5*10
    assert len(out) == 1 and out[0].side == "SELL" and out[0].quantity == 1
    assert "익절" in out[0].reason


def test_stop_loss_exit():
    strat = ReversionStrategy(StrategyParams(tp_k=1.5, sl_k=1.0))
    _armed(strat, "X", 100.0, 10.0)
    out = strat.on_price("X", 90.0, held=1)         # 100 - 1.0*10
    assert out and "손절" in out[0].reason


def test_trailing_exit():
    strat = ReversionStrategy(StrategyParams(tp_k=100.0, sl_k=100.0, trail_k=1.2))
    _armed(strat, "X", 100.0, 10.0)
    assert strat.on_price("X", 130.0, held=1) == []  # 고점 130 갱신, 청산 아님
    out = strat.on_price("X", 117.0, held=1)         # 130 - 1.2*10 = 118 ≥ 117
    assert out and "트레일링" in out[0].reason


def test_time_stop_exit():
    strat = ReversionStrategy(StrategyParams(tp_k=100.0, sl_k=100.0, trail_k=100.0, max_hold_bars=5))
    st = _armed(strat, "X", 100.0, 10.0)
    st.hold_bars = 5
    out = strat.on_price("X", 100.0, held=1)
    assert out and "타임스톱" in out[0].reason


def test_no_exit_when_flat():
    strat = build_strategy(StrategyParams())
    assert strat.on_price("X", 100.0, held=0) == []


def test_on_bar_holding_increments_holdbars_and_no_entry():
    strat = ReversionStrategy(StrategyParams())
    out = strat.on_bar("X", Bar(0, 100, 101, 99, 100), held=1)
    assert out == []                                 # 보유 중엔 진입 없음
    assert strat._state("X").hold_bars == 1


def test_reversion_entry_predicate():
    strat = ReversionStrategy(StrategyParams(entry_z=1.5, rsi_oversold=30))
    st = strat._state("X")
    for v in [100, 102, 98, 101, 99, 100, 103, 97, 100, 101,
              99, 100, 102, 98, 100, 101, 99, 100, 100, 100]:
        st.roll.update(float(v))
    mean, std = st.roll.sma(), st.roll.std()
    st.last_rsi = 25.0
    assert strat._entry(st, mean - 2 * std) is True   # z=-2 ≤ -1.5, rsi ≤ 30
    assert strat._entry(st, mean) is False             # z = 0
    st.last_rsi = 55.0
    assert strat._entry(st, mean - 2 * std) is False   # 과매도 아님


def test_momentum_entry_predicate():
    strat = MomentumStrategy(StrategyParams(rsi_overbought=70))
    st = strat._state("X")
    st.ema_fast.value, st.ema_slow.value = 110.0, 100.0
    for v in [100, 101, 102, 103, 104]:
        st.roll.update(float(v))                       # 윈도우 고가 104
    st.last_rsi = 60.0
    assert strat._entry(st, 104.0) is True             # 상승추세 + 신고가 돌파 + rsi<70
    assert strat._entry(st, 103.0) is False            # 신고가 미달
    st.last_rsi = 75.0
    assert strat._entry(st, 104.0) is False            # 과열
    st.last_rsi, st.ema_fast.value = 60.0, 90.0
    assert strat._entry(st, 104.0) is False            # 추세 하락


def test_warmup_populates_indicators_without_signals(make_bars):
    strat = ReversionStrategy(StrategyParams())
    strat.warmup("X", make_bars([100, 101, 102, 103, 104, 105]))
    st = strat._state("X")
    assert st.last_close == 105
    assert st.ema_fast.value is not None               # 지표가 채워짐
