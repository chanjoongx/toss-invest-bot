"""라이브 체결 정교화 — 부분체결 증분 원장 기록 + EOD 자동청산."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from bot.orders import OrderRecord, OrderTracker


def test_adopt_marks_existing_fills_as_recorded():
    t = OrderTracker()
    rec = t.adopt({"orderId": "X", "symbol": "005930", "side": "BUY", "quantity": "5",
                   "status": "PARTIAL_FILLED",
                   "execution": {"filledQuantity": "3", "averageFilledPrice": "1000"}})
    assert rec is not None
    assert rec.filled_qty == 3
    assert rec.last_recorded_qty == 3       # 기존 체결분은 재기록 안 함(홀딩에 이미 반영)


def test_incremental_fill_records_deltas_with_avg_cost(make_engine):
    eng = make_engine("regularMarket")
    rec = OrderRecord("O1", "005930", "BUY", 5)
    rec.filled_qty, rec.avg_fill, rec.status = 2, 1000.0, "PARTIAL_FILLED"
    asyncio.run(eng._record_fills(rec))
    assert rec.last_recorded_qty == 2
    rec.filled_qty, rec.avg_fill, rec.status = 5, 1010.0, "FILLED"
    asyncio.run(eng._record_fills(rec))
    assert rec.last_recorded_qty == 5
    lot = eng.ledger._pos["005930"]
    assert lot.qty == 5
    assert lot.avg == pytest.approx((2 * 1000 + 3 * 1010) / 5)   # 증분 평균원가 1006


def test_incremental_fill_is_idempotent(make_engine):
    eng = make_engine("regularMarket")
    rec = OrderRecord("O1", "005930", "BUY", 3)
    rec.filled_qty, rec.avg_fill, rec.status = 3, 1000.0, "FILLED"
    asyncio.run(eng._record_fills(rec))
    asyncio.run(eng._record_fills(rec))     # 다시 폴링돼도 증분 0 → 재기록 없음
    assert eng.ledger._pos["005930"].qty == 3


class _ClockNearClose:
    async def is_tradeable(self, symbol):
        return True, "regularMarket"

    async def minutes_to_close(self, symbol):
        return 2.0                          # 마감 2분 전


def test_eod_flatten_forces_sell_near_close(make_engine, monkeypatch):
    monkeypatch.setenv("EOD_FLATTEN", "true")
    monkeypatch.setenv("EOD_FLATTEN_MINUTES", "5")
    eng = make_engine("regularMarket")
    eng.positions["005930"] = 3
    eng.clock = _ClockNearClose()
    q = {"price": 70000.0, "ts": datetime(2026, 6, 5, 10, 0, tzinfo=UTC), "currency": "KRW"}
    asyncio.run(eng._evaluate_symbol("005930", q))
    assert len(eng.client.placed) == 1
    assert eng.client.placed[0]["side"] == "SELL"
    assert eng.client.placed[0]["quantity"] == 3


def test_eod_flatten_off_by_default(make_engine):
    eng = make_engine("regularMarket")      # EOD_FLATTEN 미설정 → 비활성
    eng.positions["005930"] = 3
    eng.clock = _ClockNearClose()
    q = {"price": 70000.0, "ts": datetime(2026, 6, 5, 10, 0, tzinfo=UTC), "currency": "KRW"}
    asyncio.run(eng._evaluate_symbol("005930", q))
    assert eng.client.placed == []          # 강제청산 없음
