"""트레이드 원장 — 체결을 기록하고 라운드트립 실현손익을 계산·영속(JSONL).

평균원가(average cost) 방식: BUY 는 평단/수량을 누적, SELL 은 매도수량만큼 평단 대비 실현손익을
확정한다(부분청산 지원). 일자별·통화별 실현손익 합계를 제공해 일일 손실限 판정에 쓴다.
알림처럼, 원장 기록 실패도 봇을 죽이면 안 되므로 파일 IO 는 방어적으로 처리한다.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .config import is_kr_symbol, now_kst

log = logging.getLogger("bot.ledger")

LEDGER_FILE = Path("state/trades.jsonl")
PAPER_LEDGER_FILE = Path("state/paper_trades.jsonl")


@dataclass
class _Lot:
    qty: float = 0.0
    avg: float = 0.0     # 평균 매입가


@dataclass
class Ledger:
    path: Path = LEDGER_FILE
    _pos: dict[str, _Lot] = field(default_factory=dict)
    _realized: dict[str, float] = field(default_factory=dict)   # 통화 → 오늘 실현손익
    _day: str = ""

    def __post_init__(self) -> None:
        self._day = now_kst().date().isoformat()
        self._load_today()

    @staticmethod
    def _cur(symbol: str) -> str:
        return "KRW" if is_kr_symbol(symbol) else "USD"

    def _roll_day(self) -> None:
        today = now_kst().date().isoformat()
        if today != self._day:
            self._day, self._realized = today, {}

    def seed_position(self, symbol: str, qty: float, avg: float) -> None:
        """기존 보유분의 평단/수량을 원장에 시드(재시작 대비). 실현손익엔 영향 없음."""
        self._pos[symbol] = _Lot(qty=qty, avg=avg)

    def record_fill(self, symbol: str, side: str, qty: float, price: float) -> float:
        """체결 1건 기록. SELL 이면 이번 청산의 실현손익(통화 단위)을 반환(BUY 는 0)."""
        self._roll_day()
        lot = self._pos.setdefault(symbol, _Lot())
        realized = 0.0
        if side == "BUY":
            total = lot.qty + qty
            lot.avg = (lot.avg * lot.qty + price * qty) / total if total > 0 else price
            lot.qty = total
        else:  # SELL
            matched = min(qty, lot.qty) if lot.qty > 0 else 0.0
            if matched > 0:
                realized = (price - lot.avg) * matched
                lot.qty -= matched
                if lot.qty <= 0:
                    lot.qty, lot.avg = 0.0, 0.0
                cur = self._cur(symbol)
                self._realized[cur] = self._realized.get(cur, 0.0) + realized
        self._append({"ts": now_kst().isoformat(), "day": self._day, "symbol": symbol,
                      "side": side, "qty": qty, "price": price, "realized": realized})
        return realized

    def daily_realized(self, currency: str) -> float:
        """오늘(KST) 해당 통화의 실현손익 합계."""
        self._roll_day()
        return self._realized.get(currency, 0.0)

    def _append(self, row: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            log.warning("원장 기록 실패(무시): %s %s", row.get("side"), row.get("symbol"))

    def _load_today(self) -> None:
        """오늘자 SELL 실현손익을 파일에서 복구(재시작해도 일일 손실限 유지)."""
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except (FileNotFoundError, OSError):
            return
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("day") == self._day and row.get("side") == "SELL":
                cur = self._cur(str(row.get("symbol", "")))
                self._realized[cur] = self._realized.get(cur, 0.0) + float(row.get("realized", 0.0))
