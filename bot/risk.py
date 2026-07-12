"""리스크 가드 — 봇이 폭주하거나 한도를 넘지 않도록 막는 안전장치.

- 하루 주문 수 상한 (레이트리밋 '비정상 부하' 제재 예방 겸용) — 재시작해도 유지(영속)
- 1회 주문 명목금액 상한 (통화별: KRW / USD)
- 종목당 보유수량(노출) 상한
- 종목별 연속주문 쿨다운
- 일일 실현손실 限 — 손실이 한도 이상이면 신규 진입만 중단(청산은 계속; 0=비활성)
- KILL 파일 존재 시 전체 매매 즉시 중단(kill switch)
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from .config import Config, now_kst
from .strategy import Signal

log = logging.getLogger("bot.risk")

KILL_FILE = Path("KILL")
STATE_FILE = Path("state/risk.json")


class RiskGuard:
    def __init__(self, cfg: Config):
        self._cfg = cfg
        self._day = now_kst().date().isoformat()
        self._orders_today = 0
        self._last_order_at: dict[str, float] = {}
        self._load()

    # ── 영속(일일 카운터) ──
    def _load(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if data.get("day") == self._day:
                self._orders_today = int(data.get("orders_today", 0))
                log.info("리스크 상태 복구: 오늘 주문 %d건", self._orders_today)
        except (FileNotFoundError, ValueError, OSError):
            pass

    def _save(self) -> None:
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(json.dumps({"day": self._day, "orders_today": self._orders_today}),
                                  encoding="utf-8")
        except OSError:
            pass

    def _roll_day(self) -> None:
        today = now_kst().date().isoformat()
        if today != self._day:
            self._day, self._orders_today = today, 0
            self._save()
            log.info("날짜 변경 → 일일 주문 카운터 리셋")

    def killed(self) -> bool:
        return KILL_FILE.exists()

    def check(self, sig: Signal, ref_price: float, position_shares: int,
              currency: str = "KRW", daily_realized: float = 0.0) -> tuple[bool, str]:
        """주문 허용 여부 판정. (ok, reason). currency 로 명목금액/손실 한도를 선택.
        daily_realized 는 오늘 실현손익(해당 통화) — 일일 손실限 판정에만 쓴다(진입 전용)."""
        self._roll_day()

        if self.killed():
            return False, "KILL switch 활성화"

        # 청산(SELL)은 캡으로 막지 않는다 — 손절/익절이 쿨다운·한도에 걸려 무방비가 되면 안 됨.
        # (KILL 스위치만 전체를 멈춤)
        if sig.side == "SELL":
            return True, "exit"

        # 일일 실현손실 限 (진입에만) — 손실이 한도 이상이면 신규 진입 정지
        loss_limit = self._cfg.max_daily_loss_usd if currency == "USD" else self._cfg.max_daily_loss_krw
        if loss_limit > 0 and daily_realized <= -loss_limit:
            return False, f"일일 손실限 도달({daily_realized:.0f} {currency} ≤ -{loss_limit})"

        if self._orders_today >= self._cfg.max_orders_per_day:
            return False, f"일일 주문 한도 초과({self._cfg.max_orders_per_day})"

        last = self._last_order_at.get(sig.symbol, 0)
        if time.monotonic() - last < self._cfg.per_symbol_cooldown_sec:
            return False, "쿨다운 중"

        limit = self._cfg.max_notional_usd if currency == "USD" else self._cfg.max_notional_per_order
        if sig.quantity is not None and ref_price > 0:
            notional = ref_price * sig.quantity
            if notional > limit:
                return False, f"1회 주문금액 상한 초과({notional:.0f} {currency} > {limit})"
        if sig.order_amount is not None and sig.order_amount > limit:
            return False, f"1회 주문금액 상한 초과({sig.order_amount} {currency} > {limit})"

        if (sig.side == "BUY" and sig.quantity is not None
                and position_shares + sig.quantity > self._cfg.max_shares_per_symbol):
            return False, f"종목당 보유수량 상한 초과({self._cfg.max_shares_per_symbol})"

        return True, "ok"

    def record(self, sig: Signal) -> None:
        self._orders_today += 1
        self._last_order_at[sig.symbol] = time.monotonic()
        self._save()
