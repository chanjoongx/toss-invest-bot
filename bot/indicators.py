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


class MACD:
    """MACD — (EMA_fast − EMA_slow) 와 그 시그널선(EMA), 히스토그램(macd − signal)."""

    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9):
        self._fast = EMA(fast)
        self._slow = EMA(slow)
        self._signal = EMA(signal)
        self.macd: float | None = None
        self.signal: float | None = None
        self.hist: float | None = None

    def update(self, x: float) -> float | None:
        self.macd = self._fast.update(x) - self._slow.update(x)
        self.signal = self._signal.update(self.macd)
        self.hist = self.macd - self.signal
        return self.hist


class BollingerBands:
    """볼린저 밴드 — 중심(SMA) ± k×표준편차. %b 로 밴드 내 위치를 정규화(0=하단, 1=상단)."""

    def __init__(self, period: int = 20, k: float = 2.0):
        self._roll = Rolling(period)
        self.k = k
        self.mid: float | None = None
        self.upper: float | None = None
        self.lower: float | None = None

    def update(self, x: float) -> float | None:
        self._roll.update(x)
        m, sd = self._roll.sma(), self._roll.std()
        if m is None or sd is None:
            return None
        self.mid, self.upper, self.lower = m, m + self.k * sd, m - self.k * sd
        return self.upper

    def pct_b(self, x: float) -> float | None:
        """%b = (x − 하단) / (상단 − 하단). <0 = 하단 이탈, >1 = 상단 이탈."""
        if self.upper is None or self.lower is None or self.upper == self.lower:
            return None
        return (x - self.lower) / (self.upper - self.lower)


class ADX:
    """Wilder DMI/ADX — 추세 강도(0~100). +DI/−DI 로 방향, ADX 로 강도. 약 2×period 워밍업."""

    def __init__(self, period: int = 14):
        self.period = period
        self._ph: float | None = None
        self._pl = 0.0
        self._pc = 0.0
        self._tr: float | None = None
        self._pdm = 0.0
        self._ndm = 0.0
        self._init: list[tuple[float, float, float]] = []
        self._dxs: list[float] = []
        self.adx: float | None = None
        self.plus_di: float | None = None
        self.minus_di: float | None = None

    def update(self, high: float, low: float, close: float) -> float | None:
        if self._ph is None:
            self._ph, self._pl, self._pc = high, low, close
            return None
        up, down = high - self._ph, self._pl - low
        pdm = up if (up > down and up > 0) else 0.0
        ndm = down if (down > up and down > 0) else 0.0
        tr = max(high - low, abs(high - self._pc), abs(low - self._pc))
        self._ph, self._pl, self._pc = high, low, close

        if self._tr is None:                              # Wilder 초기 합계(period 개)
            self._init.append((tr, pdm, ndm))
            if len(self._init) < self.period:
                return None
            self._tr = sum(t for t, _, _ in self._init)
            self._pdm = sum(p for _, p, _ in self._init)
            self._ndm = sum(n for _, _, n in self._init)
        else:                                             # Wilder 평활(이전 − 이전/period + 신규)
            self._tr = self._tr - self._tr / self.period + tr
            self._pdm = self._pdm - self._pdm / self.period + pdm
            self._ndm = self._ndm - self._ndm / self.period + ndm

        assert self._tr is not None                       # 위 분기에서 항상 설정됨(타입 좁힘)
        if self._tr <= 0:
            return self.adx
        self.plus_di = 100.0 * self._pdm / self._tr
        self.minus_di = 100.0 * self._ndm / self._tr
        di_sum = self.plus_di + self.minus_di
        dx = 100.0 * abs(self.plus_di - self.minus_di) / di_sum if di_sum > 0 else 0.0

        if self.adx is None:                              # ADX = DX 의 Wilder 평활
            self._dxs.append(dx)
            if len(self._dxs) < self.period:
                return None
            self.adx = sum(self._dxs) / self.period
        else:
            self.adx = (self.adx * (self.period - 1) + dx) / self.period
        return self.adx
