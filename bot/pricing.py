"""호가단위(틱) 반올림 + 세션별 주문유형 결정 — 시간외 세션 대응.

토스 스키마(openapi.json v1.0.3) 에서 확인한 제약:
  - **시간외 세션에선 시장가(MARKET)가 거부될 수 있음** → `order-type-not-allowed`.
    그래서 정규장 밖에서는 **지정가(LIMIT) + timeInForce=DAY** 로 보낸다.
  - **KR 지정가 가격은 호가단위(틱)에 맞아야 함** — 안 맞으면 `invalid-request`
    (서버가 올바른 틱을 `data` 로 돌려줌). 아래 테이블은 2023 개정 KRX/NXT 통합 호가단위.
  - **US 지정가**: $1 이상 소수 둘째 자리, $1 미만 넷째 자리까지(그 이하 절삭).
  - **US 금액주문(orderAmount)** 은 정규장 전용 → 시간외에선 사용 불가(엔진에서 가드).

`limit_price()` 는 '체결 지향(marketable)' 지정가를 만든다: 매수는 틱 올림, 매도는 틱 내림
(현재가를 호가에 맞춰 ≤1틱 가로지름). `slip_ticks` 로 추가로 더 가로질러 체결 확률을 높일 수 있다.
"""
from __future__ import annotations

import math

from .config import is_kr_symbol

# (상한가격_미만, 호가단위) — 오름차순. KRX/NXT 통합 호가단위(2023~).
_KR_TICKS: list[tuple[float, int]] = [
    (2_000, 1),
    (5_000, 5),
    (20_000, 10),
    (50_000, 50),
    (200_000, 100),
    (500_000, 500),
    (float("inf"), 1_000),
]


def kr_tick(price: float) -> int:
    """가격대별 KRX/NXT 호가단위(원)."""
    for upper, tick in _KR_TICKS:
        if price < upper:
            return tick
    return 1_000


def round_kr(price: float, side: str, slip_ticks: int = 0) -> int:
    """KR 가격을 호가단위에 맞춤. 매수=올림(+slip), 매도=내림(-slip)."""
    tick = kr_tick(price)
    if side == "BUY":
        units = math.ceil(price / tick) + max(slip_ticks, 0)
    else:
        units = math.floor(price / tick) - max(slip_ticks, 0)
    return max(int(units) * tick, tick)   # 최소 1틱(0원/음수 방지)


def round_us(price: float, side: str, slip_ticks: int = 0) -> float:
    """US 가격을 소수 자릿수 규칙에 맞춤. $1↑ 2자리, $1↓ 4자리. 매수=올림, 매도=내림."""
    decimals = 2 if price >= 1 else 4
    factor = 10 ** decimals
    step = 1 / factor
    if side == "BUY":
        val = (math.ceil(price * factor) + max(slip_ticks, 0)) / factor
    else:
        val = (math.floor(price * factor) - max(slip_ticks, 0)) / factor
    return max(round(val, decimals), step)


def limit_price(symbol: str, ref_price: float, side: str, slip_ticks: int = 0):
    """현재가 기준 체결지향 지정가. KR→int(원), US→float($)."""
    if is_kr_symbol(symbol):
        return round_kr(ref_price, side, slip_ticks)
    return round_us(ref_price, side, slip_ticks)


def is_regular_session(session_name: str | None) -> bool:
    """세션명이 정규장인지. 정규장이면 시장가 그대로, 그 외(프리/애프터/데이)는 지정가 전환."""
    return session_name is not None and "regular" in session_name.lower()
