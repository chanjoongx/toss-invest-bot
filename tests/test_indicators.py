"""스트리밍 지표 검증 — 알려진 입력에 대한 정확한 출력."""
from __future__ import annotations

import math

from bot.indicators import ATR, EMA, RSI, Rolling


def test_ema_period1_is_identity():
    e = EMA(1)  # k = 2/(1+1) = 1.0 → 항상 최신값
    assert e.value is None
    assert e.update(5.0) == 5.0
    assert e.update(10.0) == 10.0


def test_ema_smoothing():
    e = EMA(2)  # k = 2/3
    assert e.update(3.0) == 3.0
    assert math.isclose(e.update(6.0), 5.0)  # (6-3)*2/3 + 3 = 5


def test_rsi_warmup_returns_none():
    r = RSI(3)
    assert r.update(10.0) is None
    assert r.update(11.0) is None
    assert r.update(12.0) is None  # 아직 period 미충족


def test_rsi_all_gains_is_100():
    r = RSI(2)
    assert r.update(1.0) is None
    assert r.update(2.0) is None
    assert r.update(3.0) == 100.0  # 손실 0 → 100


def test_rsi_all_losses_is_0():
    r = RSI(2)
    r.update(4.0)
    r.update(3.0)
    assert r.update(2.0) == 0.0  # 이득 0 → 0


def test_atr_wilder():
    a = ATR(2)
    assert a.update(10, 8, 9) is None            # TR=2, 워밍업
    assert math.isclose(a.update(12, 9, 11), 2.5)  # TR=max(3,3,0)=3 → (2+3)/2
    assert math.isclose(a.update(11, 10, 10), 1.75)  # TR=max(1,0,1)=1 → (2.5+1)/2


def test_rolling_stats_population():
    r = Rolling(8)
    for x in [2, 4, 4, 4, 5, 5, 7, 9]:  # 평균 5, 모집단 표준편차 2
        r.update(x)
    assert r.full
    assert math.isclose(r.sma(), 5.0)
    assert math.isclose(r.std(), 2.0)
    assert r.high() == 9
    assert r.low() == 2
    assert math.isclose(r.zscore(7), 1.0)
    assert math.isclose(r.zscore(3), -1.0)


def test_rolling_guards_small_sample():
    r = Rolling(3)
    r.update(5.0)
    assert not r.full
    assert r.std() is None          # n<2
    assert r.zscore(5.0) is None    # std 없음 → None
    assert r.sma() == 5.0


def test_rolling_zero_variance_zscore_none():
    r = Rolling(4)
    for _ in range(4):
        r.update(100.0)
    assert r.std() == 0.0
    assert r.zscore(100.0) is None  # 0 분산 → None (0 나눗셈 방지)
