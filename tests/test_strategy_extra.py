"""신규 전략(bollinger/macd) + 진입 필터(ADX/변동성) + 브레이크이븐 청산 검증."""
from __future__ import annotations

from bot.strategy import (
    BollingerStrategy,
    MacdStrategy,
    ReversionStrategy,
    StrategyParams,
    build_strategy,
)


def test_bollinger_entry_predicate():
    strat = BollingerStrategy(StrategyParams(rsi_oversold=30))
    st = strat._state("X")
    st.bb_pct, st.last_rsi = -0.1, 25.0
    assert strat._entry(st, 100.0) is True          # 하단밴드 이탈 + 과매도
    st.bb_pct = 0.5
    assert strat._entry(st, 100.0) is False          # 밴드 안
    st.bb_pct, st.last_rsi = -0.1, 50.0
    assert strat._entry(st, 100.0) is False          # 과매도 아님


def test_macd_entry_predicate():
    strat = MacdStrategy(StrategyParams(rsi_overbought=70))
    st = strat._state("X")
    st.ema_fast.value, st.ema_slow.value, st.last_rsi = 110.0, 100.0, 60.0
    st.macd_hist_prev, st.macd_hist = -0.5, 0.3       # 음→양 상향돌파
    assert strat._entry(st, 100.0) is True
    st.macd_hist_prev, st.macd_hist = 0.1, 0.3        # 이미 양수 → 돌파 아님
    assert strat._entry(st, 100.0) is False
    st.macd_hist_prev, st.macd_hist = -0.5, 0.3
    st.ema_fast.value = 90.0                          # 추세 하락
    assert strat._entry(st, 100.0) is False


def test_filter_min_adx_regime():
    strat = ReversionStrategy(StrategyParams(min_adx=25.0))
    st = strat._state("X")
    st.adx_val = 30.0
    assert strat._filters_ok(st, 100.0) is True       # 추세 충분
    st.adx_val = 10.0
    assert strat._filters_ok(st, 100.0) is False       # 추세 약함 → 보류
    st.adx_val = None
    assert strat._filters_ok(st, 100.0) is False       # 미형성 → 보수적 보류


def test_filter_max_adx_regime():
    strat = ReversionStrategy(StrategyParams(max_adx=20.0))
    st = strat._state("X")
    st.adx_val = 10.0
    assert strat._filters_ok(st, 100.0) is True
    st.adx_val = 30.0
    assert strat._filters_ok(st, 100.0) is False


def test_filter_volatility_band():
    strat = ReversionStrategy(StrategyParams(min_atr_pct=0.005, max_atr_pct=0.02))
    st = strat._state("X")
    st.atr_val = 1.0                                   # 1/100 = 0.01, 밴드 안
    assert strat._filters_ok(st, 100.0) is True
    st.atr_val = 0.1                                   # 0.001 < 0.005 → 너무 잠잠
    assert strat._filters_ok(st, 100.0) is False
    st.atr_val = 5.0                                   # 0.05 > 0.02 → 너무 험함
    assert strat._filters_ok(st, 100.0) is False


def test_filters_disabled_by_default():
    strat = build_strategy(StrategyParams())           # 모든 필터 0
    st = strat._state("X")
    st.adx_val, st.atr_val = None, None
    assert strat._filters_ok(st, 100.0) is True         # 비활성 → 항상 통과


def test_breakeven_arms_then_exits_at_entry():
    strat = ReversionStrategy(StrategyParams(tp_k=100.0, sl_k=100.0, trail_k=100.0, breakeven_k=1.0))
    strat._state("X").atr_val = 10.0
    strat.set_entry("X", 100.0)                         # vol=10, 무장선 = 100 + 1.0*10 = 110
    assert strat.on_price("X", 112.0, held=1) == []     # 고점 112 → 무장(청산 아님)
    out = strat.on_price("X", 99.0, held=1)             # 진입가 이하 복귀 → 브레이크이븐
    assert out and "브레이크이븐" in out[0].reason


def test_breakeven_off_by_default():
    strat = ReversionStrategy(StrategyParams(tp_k=100.0, sl_k=100.0, trail_k=100.0))  # breakeven_k=0
    strat._state("X").atr_val = 10.0
    strat.set_entry("X", 100.0)
    strat.on_price("X", 112.0, held=1)
    assert strat.on_price("X", 99.0, held=1) == []      # 무장 안 됨 → 청산 없음


def test_build_strategy_registry():
    assert type(build_strategy(StrategyParams(name="bollinger"))).__name__ == "BollingerStrategy"
    assert type(build_strategy(StrategyParams(name="macd"))).__name__ == "MacdStrategy"
    assert type(build_strategy(StrategyParams(name="unknown"))).__name__ == "ReversionStrategy"
