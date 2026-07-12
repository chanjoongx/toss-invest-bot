"""틱(현재가 폴링) → 1분(또는 N분) OHLC 봉 집계.

WebSocket 이 없어 시세를 폴링하므로, 폴링된 현재가를 분 단위로 묶어 봉을 만듭니다.
이렇게 만든 봉으로 전략을 평가하면 캔들 기반 백테스트와 동일한 시간해상도가 됩니다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Bar:
    minute: int          # epoch 분 (분 단위 버킷 키)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def minute_key(ts: datetime) -> int:
    """aware/naive datetime → epoch 분(정수)."""
    return int(ts.timestamp()) // 60


class BarBuilder:
    """현재가를 한 개씩 먹여(update) 분이 바뀌면 '완성된 직전 봉'을 반환."""

    def __init__(self) -> None:
        self._cur: Bar | None = None

    def update(self, price: float, ts: datetime) -> Bar | None:
        m = minute_key(ts)
        if self._cur is None:
            self._cur = Bar(m, price, price, price, price)
            return None
        if m != self._cur.minute:
            done = self._cur
            self._cur = Bar(m, price, price, price, price)
            return done
        b = self._cur
        b.high = max(b.high, price)
        b.low = min(b.low, price)
        b.close = price
        return None

    @property
    def current(self) -> Bar | None:
        return self._cur
