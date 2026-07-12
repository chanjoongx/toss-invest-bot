"""주문 체결추적(OrderTracker) 검증 — 상태 전이·유효포지션·중복방지·정리."""
from __future__ import annotations

from bot.orders import TERMINAL, OrderTracker


def test_register_and_pending_delta_buy():
    t = OrderTracker()
    t.register("O1", "005930", "BUY", 5)
    assert t.has_open("005930")
    assert t.open_ids() == ["O1"]
    assert t.pending_delta("005930") == 5   # BUY 잔량 +


def test_partial_then_full_fill_transitions():
    t = OrderTracker()
    t.register("O1", "005930", "BUY", 5)
    t.update({"orderId": "O1", "status": "PARTIAL_FILLED",
              "execution": {"filledQuantity": "2", "averageFilledPrice": "100"}})
    rec = t._orders["O1"]
    assert rec.filled_qty == 2 and rec.avg_fill == 100.0
    assert rec.remaining == 3 and rec.open
    assert t.pending_delta("005930") == 3

    t.update({"orderId": "O1", "status": "FILLED",
              "execution": {"filledQuantity": "5", "averageFilledPrice": "100"}})
    assert not rec.open
    assert t.open_ids() == []
    assert not t.has_open("005930")
    assert t.pending_delta("005930") == 0


def test_sell_pending_delta_is_negative():
    t = OrderTracker()
    t.register("O2", "AAPL", "SELL", 3)
    assert t.pending_delta("AAPL") == -3


def test_adopt_creates_and_updates():
    t = OrderTracker()
    rec = t.adopt({"orderId": "X", "symbol": "005930", "side": "BUY",
                   "quantity": "4", "status": "PENDING"})
    assert rec is not None and rec.qty == 4 and rec.open
    assert t.has_open("005930")


def test_terminal_set_and_prune():
    assert {"FILLED", "CANCELED", "REJECTED", "REPLACED"} == TERMINAL
    t = OrderTracker()
    for i in range(600):
        t.register(f"o{i}", "S", "BUY", 1)
        t.update({"orderId": f"o{i}", "status": "FILLED"})
    t.prune(keep=500)
    assert len(t._orders) <= 500
