"""그룹별 비동기 레이트리밋.

토스 Open API 는 그룹별 초당 호출 한도가 다릅니다. 한도를 넘기면 429 가 나고,
'비정상 부하'가 반복되면 약관상 이용중지(1회)·해지(3회) 사유가 되므로 보수적으로
스페이싱(요청 간 최소 간격 = 1/rate)으로 제한합니다.

문서 기준 그룹별 한도(초당):
  AUTH 5 · ACCOUNT 1 · ASSET 5 · STOCK 5 · MARKET_INFO 3 · MARKET_DATA 10
  MARKET_DATA_CHART 5 · ORDER 6(09:00–09:10 KST 3) · ORDER_HISTORY 5 · ORDER_INFO 6(피크 3)
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import time as dtime

from .config import now_kst


class RateLimiter:
    """요청 사이 최소 간격(1/rate)을 강제하는 단순·안전한 리미터. rate 는 동적 가능."""

    def __init__(self, rate_per_sec: float | Callable[[], float]):
        self._rate_fn = rate_per_sec if callable(rate_per_sec) else (lambda: rate_per_sec)
        self._lock = asyncio.Lock()
        self._next_at = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            rate = max(self._rate_fn(), 0.001)
            interval = 1.0 / rate
            now = time.monotonic()
            wait = self._next_at - now
            if wait > 0:
                await asyncio.sleep(wait)
                now = time.monotonic()
            self._next_at = max(now, self._next_at) + interval


def _order_rate() -> float:
    """ORDER/ORDER_INFO 그룹: 개장 피크(09:00–09:10 KST)엔 3/s, 평소 6/s."""
    t = now_kst().time()
    return 3.0 if dtime(9, 0) <= t < dtime(9, 10) else 6.0


def build_limiters() -> dict[str, RateLimiter]:
    return {
        "AUTH": RateLimiter(5),
        "ACCOUNT": RateLimiter(1),
        "ASSET": RateLimiter(5),
        "STOCK": RateLimiter(5),
        "MARKET_INFO": RateLimiter(3),
        "MARKET_DATA": RateLimiter(10),
        "MARKET_DATA_CHART": RateLimiter(5),
        "ORDER": RateLimiter(_order_rate),
        "ORDER_HISTORY": RateLimiter(5),
        "ORDER_INFO": RateLimiter(_order_rate),
    }
