"""주문 체결 추적 — 전송한 주문을 get_order 로 폴링해 체결/취소/거부까지 따라가고,
중복 주문 방지(in-flight)와 실체결 평단 보정을 지원.

주문 상태(lifecycle): PENDING → PARTIAL_FILLED → FILLED / CANCELED / REJECTED / REPLACED ...
"""
from __future__ import annotations

from dataclasses import dataclass

# 더 이상 변하지 않는(추적 종료) 상태
TERMINAL = {"FILLED", "CANCELED", "REJECTED", "REPLACED"}


def _num(x, default: float = 0.0) -> float:
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return default


@dataclass
class OrderRecord:
    order_id: str
    symbol: str
    side: str
    qty: int
    status: str = "PENDING"
    filled_qty: int = 0
    avg_fill: float | None = None
    client_order_id: str | None = None
    terminal_notified: bool = False
    last_recorded_qty: int = 0     # 원장에 이미 기록한 누적 체결수량(부분체결 증분 기록용)
    realized_pnl: float = 0.0      # 이 주문으로 누적 실현손익(SELL)

    @property
    def open(self) -> bool:
        return self.status not in TERMINAL

    @property
    def remaining(self) -> int:
        return max(self.qty - self.filled_qty, 0)


class OrderTracker:
    def __init__(self) -> None:
        self._orders: dict[str, OrderRecord] = {}

    def register(self, order_id: str, symbol: str, side: str, qty: int,
                 client_order_id: str | None = None) -> OrderRecord:
        rec = OrderRecord(order_id, symbol, side, int(qty), client_order_id=client_order_id)
        self._orders[order_id] = rec
        return rec

    def adopt(self, order_dict: dict) -> OrderRecord | None:
        """list_orders(OPEN) 등으로 받은 주문을 추적 대상으로 편입(기동 동기화용)."""
        oid = order_dict.get("orderId")
        if not oid:
            return None
        if oid not in self._orders:
            self._orders[oid] = OrderRecord(
                oid, order_dict.get("symbol", ""), order_dict.get("side", ""),
                int(_num(order_dict.get("quantity", 0))))
        rec = self.update(order_dict)
        if rec is not None:
            rec.last_recorded_qty = rec.filled_qty   # 기존 체결분은 이미 holdings 반영 — 재기록 방지
        return rec

    def update(self, order_dict: dict) -> OrderRecord | None:
        """get_order 결과(result)로 상태/체결 갱신. 갱신된 레코드 반환."""
        oid = order_dict.get("orderId")
        if oid not in self._orders:
            return self.adopt(order_dict)
        r = self._orders[oid]
        r.status = order_dict.get("status", r.status)
        ex = order_dict.get("execution") or {}
        r.filled_qty = int(_num(ex.get("filledQuantity", r.filled_qty)))
        ap = ex.get("averageFilledPrice")
        if ap not in (None, ""):
            r.avg_fill = _num(ap)
        return r

    def open_ids(self) -> list[str]:
        return [oid for oid, r in self._orders.items() if r.open]

    def has_open(self, symbol: str) -> bool:
        """해당 종목에 추적 중(미터미널)인 주문이 있는지 — 중복/반대주문 방지용."""
        return any(r.open and r.symbol == symbol for r in self._orders.values())

    def pending_delta(self, symbol: str) -> int:
        """미체결 잔량의 부호합(BUY +, SELL -). 유효 포지션 = 실보유 + pending_delta."""
        d = 0
        for r in self._orders.values():
            if r.open and r.symbol == symbol:
                d += r.remaining if r.side == "BUY" else -r.remaining
        return d

    def prune(self, keep: int = 500) -> None:
        """터미널 주문이 너무 쌓이면 오래된 것부터 정리(메모리)."""
        if len(self._orders) <= keep:
            return
        terminal = [oid for oid, r in self._orders.items() if not r.open]
        for oid in terminal[: len(self._orders) - keep]:
            self._orders.pop(oid, None)
