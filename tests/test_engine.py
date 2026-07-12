"""엔진 통합 검증 — 세션별 주문유형 전환 + 장외 게이팅 + _sleep 누수/조기깨움.
(이전 tests/test_extended_sessions.py 를 pytest 네이티브로 대체)"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from bot.strategy import Signal


def test_regular_kr_stays_market(make_engine):
    eng = make_engine("regularMarket")
    asyncio.run(eng._execute(Signal("005930", "BUY", "MARKET", quantity=1), 70050.0, "KRW"))
    (p,) = eng.client.placed
    assert p["order_type"] == "MARKET"
    assert p["price"] is None
    assert p["time_in_force"] is None


def test_extended_kr_converts_to_limit(make_engine):
    eng = make_engine("preMarket")
    asyncio.run(eng._execute(Signal("005930", "BUY", "MARKET", quantity=1), 70050.0, "KRW"))
    p = eng.client.placed[0]
    assert p["order_type"] == "LIMIT"
    assert p["price"] == 70100                       # 매수 = 틱 올림
    assert p["time_in_force"] == "DAY"
    assert p["order_amount"] is None


def test_extended_us_sell_bypasses_caps_and_limits(make_engine):
    eng = make_engine("afterMarket")
    asyncio.run(eng._execute(Signal("AAPL", "SELL", "MARKET", quantity=3), 185.257, "USD"))
    p = eng.client.placed[0]
    assert p["order_type"] == "LIMIT"
    assert p["price"] == pytest.approx(185.25)       # 매도 = 내림
    assert p["quantity"] == 3


def test_daymarket_us_buy_limit(make_engine):
    eng = make_engine("dayMarket")
    asyncio.run(eng._execute(Signal("AAPL", "BUY", "MARKET", quantity=1), 185.257, "USD"))
    p = eng.client.placed[0]
    assert p["order_type"] == "LIMIT"
    assert p["price"] == pytest.approx(185.26)


def test_closed_session_skips_bar_and_order(make_engine):
    eng = make_engine(None, ok=False)
    q = {"price": 70000.0, "ts": datetime(2026, 6, 5, 10, 0, tzinfo=UTC), "currency": "KRW"}
    asyncio.run(eng._evaluate_symbol("005930", q))
    assert eng._bars["005930"].current is None       # 장외엔 봉 미집계
    assert eng.client.placed == []


def test_open_session_aggregates_bar(make_engine):
    eng = make_engine("regularMarket")
    q = {"price": 70000.0, "ts": datetime(2026, 6, 5, 10, 0, tzinfo=UTC), "currency": "KRW"}
    asyncio.run(eng._evaluate_symbol("005930", q))
    assert eng._bars["005930"].current is not None


def test_sleep_no_task_leak(make_engine):
    async def go():
        eng = make_engine("regularMarket")
        await eng._sleep(0.05)                        # 타임아웃 경로
        return len(getattr(eng._stop, "_waiters", []) or [])

    assert asyncio.run(go()) == 0


def test_sleep_wakes_on_stop(make_engine):
    async def go():
        eng = make_engine("regularMarket")
        eng._stop.set()
        await asyncio.wait_for(eng._sleep(100.0), timeout=1.0)  # 즉시 반환해야
        return True

    assert asyncio.run(go())
