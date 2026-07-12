"""성능 최적화 검증 — 전략별로 '필요한 지표만' 계산하는지(미사용 지표는 건너뜀)."""
from __future__ import annotations

from bot.strategy import BollingerStrategy, MacdStrategy, ReversionStrategy, StrategyParams


def test_reversion_skips_unused_indicators(make_bars):
    strat = ReversionStrategy(StrategyParams())
    strat.warmup("X", make_bars([100 + i % 5 for i in range(40)]))
    st = strat._state("X")
    assert st.last_rsi is not None      # 사용 → 계산됨
    assert st.atr_val is not None
    assert st.bb_pct is None            # 미사용 → 건너뜀
    assert st.macd_hist is None
    assert st.adx_val is None


def test_bollinger_computes_bb(make_bars):
    strat = BollingerStrategy(StrategyParams())
    strat.warmup("X", make_bars([100 + i % 5 for i in range(40)]))
    assert strat._state("X").bb_pct is not None
    assert strat._state("X").macd_hist is None   # macd 는 여전히 불필요


def test_macd_computes_macd(make_bars):
    strat = MacdStrategy(StrategyParams())
    strat.warmup("X", make_bars([100 + i for i in range(40)]))
    assert strat._state("X").macd_hist is not None
    assert strat._state("X").bb_pct is None


def test_adx_filter_enables_adx_computation(make_bars):
    strat = ReversionStrategy(StrategyParams(min_adx=20.0))   # 레짐 필터 켜짐
    strat.warmup("X", make_bars([100 + i % 5 for i in range(60)]))
    assert strat._state("X").adx_val is not None
