"""호가단위 반올림 + 세션 판별 검증 (경계값 포함)."""
from __future__ import annotations

import pytest

from bot.pricing import is_regular_session, kr_tick, round_kr, round_us


@pytest.mark.parametrize(
    "price,tick",
    [
        (1999, 1), (2000, 5), (4999, 5), (5000, 10), (19999, 10),
        (20000, 50), (49999, 50), (50000, 100), (199999, 100),
        (200000, 500), (499999, 500), (500000, 1000),
    ],
)
def test_kr_tick_boundaries(price, tick):
    assert kr_tick(price) == tick


def test_round_kr_buy_ceils_sell_floors():
    assert round_kr(70050, "BUY") == 70100    # 100원 틱, 매수=올림
    assert round_kr(70050, "SELL") == 70000   # 매도=내림
    assert round_kr(70000, "BUY") == 70000    # 이미 틱에 맞음
    assert round_kr(70050, "BUY", 1) == 70200  # slip 1틱 추가


def test_round_us_decimal_rules():
    assert round_us(185.257, "BUY") == pytest.approx(185.26)   # $1↑ 2자리
    assert round_us(185.257, "SELL") == pytest.approx(185.25)
    assert round_us(0.12345, "BUY") == pytest.approx(0.1235)   # $1↓ 4자리
    assert round_us(0.12345, "SELL") == pytest.approx(0.1234)


def test_is_regular_session():
    assert is_regular_session("regularMarket")
    assert not is_regular_session("preMarket")
    assert not is_regular_session("afterMarket")
    assert not is_regular_session(None)
