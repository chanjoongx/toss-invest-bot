"""추가 지표 검증 — MACD, Bollinger Bands, ADX(DMI)."""
from __future__ import annotations

import pytest

from bot.indicators import ADX, MACD, BollingerBands


def test_macd_relationships_on_uptrend():
    m = MACD(fast=3, slow=6, signal=3)
    last = None
    for x in range(1, 11):
        last = m.update(float(x))
    assert m.macd is not None and m.signal is not None
    assert m.hist == pytest.approx(m.macd - m.signal)   # 히스토그램 정의
    assert m.macd > 0                                    # 상승추세 → EMA_fast > EMA_slow
    assert last == m.hist


def test_bollinger_bands_and_pct_b():
    bb = BollingerBands(period=8, k=2.0)
    for x in [2, 4, 4, 4, 5, 5, 7, 9]:                  # 평균 5, 모집단 표준편차 2
        bb.update(float(x))
    assert bb.mid == pytest.approx(5.0)
    assert bb.upper == pytest.approx(9.0)
    assert bb.lower == pytest.approx(1.0)
    assert bb.pct_b(5.0) == pytest.approx(0.5)
    assert bb.pct_b(9.0) == pytest.approx(1.0)
    assert bb.pct_b(1.0) == pytest.approx(0.0)


def test_bollinger_warmup_none():
    bb = BollingerBands(period=5)
    assert bb.update(10.0) is None
    assert bb.pct_b(10.0) is None


def test_adx_uptrend_plus_di_dominates():
    adx = ADX(period=5)
    val = None
    for i in range(40):
        base = 100.0 + i
        val = adx.update(base + 1, base, base + 0.5)     # 계단식 상승
    assert val is not None
    assert adx.plus_di is not None and adx.minus_di is not None
    assert adx.plus_di > adx.minus_di                    # 상승추세 → +DI 우세
    assert adx.adx is not None and adx.adx > 0


def test_adx_downtrend_minus_di_dominates():
    adx = ADX(period=5)
    for i in range(40):
        base = 100.0 - i
        adx.update(base + 1, base, base + 0.5)           # 계단식 하락
    assert adx.plus_di is not None and adx.minus_di is not None
    assert adx.minus_di > adx.plus_di                    # 하락추세 → −DI 우세


def test_adx_warmup_none():
    assert ADX(period=14).update(10, 9, 9.5) is None     # 첫 바 → None
