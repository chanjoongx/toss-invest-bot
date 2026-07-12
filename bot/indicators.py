"""스트리밍(상태 보존) 기술지표 — 라이브 틱 스트림과 백테스트에서 동일하게 사용.

각 지표는 update(x) 로 한 값씩 먹이고 현재값을 반환합니다(워밍업 중엔 None).
"""
from __future__ import annotations

import math
from collections import deque


class EMA:
    """지수이동평균."""

    def __init__(self, period: int):
        self.k = 2.0 / (period + 1)
        self.value: float | None = None

    def update(self, x: float) -> float:
        self.value = x if self.value is None else (x - self.value) * self.k + self.value
        return self.value


class RSI:
    """Wilder RSI (0~100). period 만큼 워밍업 후 값 반환."""

    def __init__(self, period: int = 14):
        self.period = period
        self._prev: float | None = None
        self._avg_gain: float | None = None
        self._avg_loss: float | None = None
        self._gains: list[float] = []
        self._losses: list[float] = []

    def update(self, x: float) -> float | None:
        if self._prev is None:
            self._prev = x
            return None
        change = x - self._prev
        self._prev = x
        gain, loss = max(change, 0.0), max(-change, 0.0)
        if self._avg_gain is None:
            self._gains.append(gain)
            self._losses.append(loss)
            if len(self._gains) < self.period:
                return None
            self._avg_gain = sum(self._gains) / self.period
            self._avg_loss = sum(self._losses) / self.period
        else:
            assert self._avg_loss is not None  # _avg_gain 과 항상 함께 설정됨(타입 좁힘용)
            self._avg_gain = (self._avg_gain * (self.period - 1) + gain) / self.period
            self._avg_loss = (self._avg_loss * (self.period - 1) + loss) / self.period
        if self._avg_loss == 0:
            return 100.0
        rs = self._avg_gain / self._avg_loss
        return 100.0 - 100.0 / (1.0 + rs)


class ATR:
    """Average True Range (Wilder). OHLC 봉의 high/low/close 로 갱신. 변동성 단위=가격."""

    def __init__(self, period: int = 14):
        self.period = period
        self._prev_close: float | None = None
        self.value: float | None = None
        self._trs: list[float] = []

    def update(self, high: float, low: float, close: float) -> float | None:
        if self._prev_close is None:
            tr = high - low
        else:
            tr = max(high - low, abs(high - self._prev_close), abs(low - self._prev_close))
        self._prev_close = close
        if self.value is None:
            self._trs.append(tr)
            if len(self._trs) < self.period:
                return None
            self.value = sum(self._trs) / self.period
        else:
            self.value = (self.value * (self.period - 1) + tr) / self.period
        return self.value


class Rolling:
    """고정 윈도우 통계 — SMA, 표준편차(모집단), 최고/최저, z-score."""

    def __init__(self, size: int):
        self.size = size
        self.buf: deque[float] = deque(maxlen=size)

    def update(self, x: float) -> Rolling:
        self.buf.append(x)
        return self

    @property
    def full(self) -> bool:
        return len(self.buf) == self.size

    def sma(self) -> float | None:
        return sum(self.buf) / len(self.buf) if self.buf else None

    def std(self) -> float | None:
        n = len(self.buf)
        if n < 2:
            return None
        m = sum(self.buf) / n
        var = sum((v - m) ** 2 for v in self.buf) / n
        return math.sqrt(var)

    def high(self) -> float | None:
        return max(self.buf) if self.buf else None

    def low(self) -> float | None:
        return min(self.buf) if self.buf else None

    def zscore(self, x: float) -> float | None:
        """현재값이 평균에서 표준편차 몇 배 떨어져 있는지."""
        s = self.std()
        m = self.sma()
        if s is None or s == 0 or m is None:
            return None
        return (x - m) / s
