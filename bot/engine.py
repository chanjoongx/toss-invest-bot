"""봇 엔진 — 시세 폴링 → 1분봉 집계 → (봉마감)진입 / (틱)청산 → 세션·리스크·체결검사 → 주문 →
체결 추적·평단 보정 → 알림. WebSocket 미제공이라 모두 REST 폴링 기반.

데이터 흐름:
  현재가 폴링 ─┬─ BarBuilder → 봉마감 시 strategy.on_bar(진입 평가)
              └─ 매 틱        strategy.on_price(청산 평가)
  유효 포지션 = 실보유(holdings) + 미체결 잔량(pending_delta)
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import replace
from datetime import datetime

from .bars import BarBuilder
from .client import ApiError, TossClient
from .config import Config, is_kr_symbol, now_kst
from .ledger import LEDGER_FILE, PAPER_LEDGER_FILE, Ledger
from .marketclock import MarketClock
from .notify import Notifier
from .orders import TERMINAL, OrderTracker
from .pricing import is_regular_session, limit_price
from .risk import RiskGuard
from .strategy import Signal, build_strategy

log = logging.getLogger("bot.engine")


def _num(x, default=0.0) -> float:
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return default


def _result(payload):
    return payload.get("result") if isinstance(payload, dict) else payload


class Engine:
    def __init__(self, cfg: Config, strategy=None):
        self.cfg = cfg
        self.client = TossClient(cfg)
        self.risk = RiskGuard(cfg)
        self.notify = Notifier(cfg)
        self.clock = MarketClock(self.client, cfg.kr_sessions, cfg.us_sessions)
        self.orders = OrderTracker()
        self.strategy = strategy or build_strategy()
        self.ledger = Ledger(path=PAPER_LEDGER_FILE if cfg.dry_run else LEDGER_FILE)
        self.positions: dict[str, int] = {}            # 실보유 수량 (live: holdings 동기화)
        self._bars: dict[str, BarBuilder] = {s: BarBuilder() for s in cfg.watch_symbols}
        self._ledger_seeded = False
        self._stop = asyncio.Event()

    # ── 유효 포지션 = 실보유 + 미체결 잔량 ──
    def _effective_held(self, symbol: str) -> int:
        return self.positions.get(symbol, 0) + self.orders.pending_delta(symbol)

    @staticmethod
    def _currency(symbol: str, hint: str | None = None) -> str:
        return hint or ("KRW" if is_kr_symbol(symbol) else "USD")

    def _sized_quantity(self, symbol: str, currency: str) -> int:
        """ATR 손절폭 기준 1회 위험예산으로 매수 수량 산정. 산정 불가 시 STRATEGY_LOT 로 폴백."""
        budget = self.cfg.risk_per_trade_usd if currency == "USD" else self.cfg.risk_per_trade_krw
        lot = self.strategy.p.lot
        if budget <= 0:
            return lot
        atr = self.strategy._state(symbol).atr_val
        stop_dist = (self.strategy.p.sl_k * atr) if atr else 0.0
        if stop_dist <= 0:
            return lot
        return max(1, min(int(budget / stop_dist), self.cfg.max_shares_per_symbol))

    # ── 기동 동기화 ──
    async def startup_sync(self) -> None:
        if not self.cfg.account_seq:
            accts = await self.client.get_accounts()
            log.warning("TOSS_ACCOUNT_SEQ 미설정. 계좌 목록:\n%s", accts)
            raise SystemExit("계좌 식별값(accountSeq)을 .env 에 설정 후 다시 실행하세요.")
        if not self.cfg.dry_run:
            await self._sync_holdings()
            try:
                res = _result(await self.client.list_orders(status="OPEN", limit=100)) or {}
                for od in (res.get("orders", []) if isinstance(res, dict) else []):
                    self.orders.adopt(od)
                log.info("기동: 미체결 주문 %d건 추적 편입", len(self.orders.open_ids()))
            except ApiError as e:
                log.warning("미체결 주문 조회 실패: %s", e)
        await self._warmup()

    async def _warmup(self) -> None:
        from .backtest import fetch_bars
        n = max(self.strategy.p.window + self.strategy.p.atr_period + self.strategy.p.ema_slow, 60)
        for symbol in self.cfg.watch_symbols:
            try:
                bars = await fetch_bars(self.client, symbol, "1m", n)
                if bars:
                    self.strategy.warmup(symbol, bars)
                    log.info("워밍업 %s: 봉 %d개", symbol, len(bars))
            except ApiError as e:
                log.warning("워밍업 실패 %s: %s", symbol, e)

    async def _sync_holdings(self) -> None:
        try:
            res = _result(await self.client.get_holdings())
        except ApiError as e:
            log.warning("잔고 조회 실패: %s", e)
            return
        items = res.get("items", []) if isinstance(res, dict) else []
        pos: dict[str, int] = {}
        for h in items:
            sym = h.get("symbol")
            if sym is not None:
                q = int(_num(h.get("quantity")))
                pos[str(sym)] = q
                # 실제 평단으로 전략 진입가 보정 + (최초 1회) 원장에 원가 시드
                ap = h.get("averagePurchasePrice")
                if ap not in (None, "") and q > 0:
                    self.strategy.set_entry(str(sym), _num(ap))
                    if not self._ledger_seeded:
                        self.ledger.seed_position(str(sym), q, _num(ap))
        self.positions = pos
        self._ledger_seeded = True

    # ── 시세 파싱 ──
    def _parse_quotes(self, payload) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for it in (_result(payload) or []):
            sym, px = it.get("symbol"), it.get("lastPrice")
            if sym is None or px is None:
                continue
            ts = it.get("timestamp")
            try:
                when = datetime.fromisoformat(ts) if ts else now_kst()
            except ValueError:
                when = now_kst()
            out[str(sym)] = {"price": _num(px), "ts": when, "currency": it.get("currency")}
        return out

    async def _sleep(self, timeout: float) -> None:
        """다음 주기까지 대기하되 stop 시 즉시 깨어남 — 타임아웃 시 내부 태스크를 취소(누수 방지)."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=max(timeout, 0.1))

    # ── 트레이딩 루프: 봉마감 진입 + 틱 청산 ──
    async def _trading_loop(self) -> None:
        while not self._stop.is_set():
            try:
                quotes = self._parse_quotes(await self.client.get_prices(self.cfg.watch_symbols))
                if not quotes:
                    log.warning("시세 추출 실패")
                for symbol in self.cfg.watch_symbols:
                    q = quotes.get(symbol)
                    if q:
                        await self._evaluate_symbol(symbol, q)
            except ApiError as e:
                log.error("trading loop API 오류: %s", e)
                await self.notify.send(f"trading loop API 오류: {e}", "error",
                                       dedup_key="trading-api-err", dedup_sec=120)
            except Exception as e:
                log.exception("trading loop 예외")
                await self.notify.send(f"trading loop 예외: {e}", "error",
                                       dedup_key="trading-exc", dedup_sec=120)
            await self._sleep(self.cfg.tick_interval_sec)

    async def _evaluate_symbol(self, symbol: str, q: dict) -> None:
        """한 종목 1틱 평가. 장 외(허용 세션 밖)면 봉 집계·전략 평가를 모두 건너뛴다 —
        장 마감 중 평탄·정체 시세가 지표(Rolling/ATR)를 오염시키고 백테스트와 어긋나는 것을 방지."""
        ok_sess, _sess = await self.clock.is_tradeable(symbol)
        if not ok_sess:
            return
        eff = self._effective_held(symbol)
        cur = self._currency(symbol, q.get("currency"))
        # 장 마감 임박 시 자동청산(옵션): 세션 종료 N분 전 보유분을 시장가 정리(밤샘 갭 위험 회피)
        if eff > 0 and self.cfg.eod_flatten:
            mins = await self.clock.minutes_to_close(symbol)
            if mins is not None and mins <= self.cfg.eod_flatten_minutes:
                await self._execute(Signal(symbol, "SELL", "MARKET", quantity=eff, reason="EOD 자동청산"),
                                    q["price"], cur)
                return
        bar = self._bars[symbol].update(q["price"], q["ts"])
        if bar is not None:                                   # 봉 마감 → 진입 평가
            for sig in self.strategy.on_bar(symbol, bar, eff):
                await self._execute(sig, q["price"], cur)
        for sig in self.strategy.on_price(symbol, q["price"], eff):  # 매 틱 → 청산
            await self._execute(sig, q["price"], cur)

    # ── 주문 실행 (게이트 + 검사 + 전송) ──
    async def _execute(self, sig: Signal, ref_price: float, currency: str) -> None:
        symbol = sig.symbol
        if self.risk.killed():
            await self.notify.send("KILL 스위치 활성 — 매매 중단", "critical", dedup_key="kill", dedup_sec=600)
            return
        # 세션 게이트
        ok_sess, sess = await self.clock.is_tradeable(symbol)
        if not ok_sess:
            log.debug("세션 외 → 스킵 %s (%s)", symbol, sess)
            return
        # 중복/반대 주문 방지(추적 중 주문 있으면 보류)
        if self.orders.has_open(symbol):
            log.debug("미체결 주문 존재 → 스킵 %s", symbol)
            return
        # 포지션 사이징(옵션): risk 모드면 ATR 손절폭 기준 위험예산으로 매수 수량 산정
        if sig.side == "BUY" and self.cfg.position_sizing == "risk" and sig.quantity is not None:
            sized = self._sized_quantity(symbol, currency)
            if sized != sig.quantity:
                sig = replace(sig, quantity=sized)
        # 리스크 (오늘 실현손익 전달 → 일일 손실限 판정)
        ok, reason = self.risk.check(sig, ref_price, max(self._effective_held(symbol), 0), currency,
                                     daily_realized=self.ledger.daily_realized(currency))
        if not ok:
            log.info("주문 거부 [%s %s] → %s", sig.side, symbol, reason)
            return
        # 국내 금액주문 미지원 가드
        if sig.order_amount is not None and is_kr_symbol(symbol):
            log.info("국내 금액주문 미지원 → 스킵 %s", symbol)
            return

        # ── 세션별 주문유형 결정: 정규장=신호 그대로(시장가), 시간외=지정가(+호가단위) ──
        # 시간외(프리/애프터/데이마켓)에선 시장가가 거부될 수 있어(order-type-not-allowed)
        # 현재가 기준 체결지향 지정가로 전환한다. 진입 신호/캐던스는 그대로(전략 불변).
        order_type, price, tif = sig.order_type, sig.price, None
        if self.cfg.extended_use_limit and not is_regular_session(sess):
            if sig.order_amount is not None:          # 금액주문은 정규장 전용
                log.info("시간외 금액주문 불가 → 스킵 %s (%s)", symbol, sess)
                return
            order_type = "LIMIT"
            price = limit_price(symbol, ref_price, sig.side, self.cfg.limit_slip_ticks)
            tif = "DAY"

        if self.cfg.dry_run:
            await self._execute_dry(sig, ref_price, order_type, price)
            return

        # 실거래 사전검사
        if self.cfg.pretrade_checks and not await self._pretrade_ok(sig, ref_price, currency):
            return
        try:
            res = _result(await self.client.place_order(
                symbol=symbol, side=sig.side, order_type=order_type, quantity=sig.quantity,
                order_amount=sig.order_amount if order_type == "MARKET" else None,
                price=price, time_in_force=tif)) or {}
            oid = res.get("orderId", "")
            self.orders.register(oid, symbol, sig.side, sig.quantity or 0, res.get("clientOrderId"))
            self.risk.record(sig)
            if sig.side == "BUY":
                self.strategy.set_entry(symbol, ref_price)   # 체결되면 평단으로 재보정
            px_str = f"@{price}" if order_type == "LIMIT" else "시장가"
            log.info("✅ 주문 전송 %s %s qty=%s %s %s [%s] → %s",
                     sig.side, symbol, sig.quantity, order_type, px_str, sess, oid)
            await self.notify.send(
                f"주문 전송 {sig.side} {symbol} qty={sig.quantity} {order_type} {px_str} [{sess}] | {sig.reason}",
                "info")
        except ApiError as e:
            log.error("주문 실패 %s %s → %s", sig.side, symbol, e)
            hint = {"order-type-not-allowed": " (이 세션은 해당 호가유형 불가 — EXTENDED_USE_LIMIT 확인)",
                    "amount-order-outside-regular-hours": " (금액주문은 정규장 전용)"}.get(e.code, "")
            await self.notify.send(f"주문 실패 {sig.side} {symbol}: {e}{hint}", "error",
                                   dedup_key=f"order-err-{symbol}", dedup_sec=60)

    async def _execute_dry(self, sig: Signal, ref_price: float,
                           order_type: str | None = None, price=None) -> None:
        order_type = order_type or sig.order_type
        px_str = f"@{price}" if (order_type == "LIMIT" and price is not None) else "시장가"
        log.info("🟡 [DRY_RUN] %s %s qty=%s type=%s %s | %s",
                 sig.side, sig.symbol, sig.quantity, order_type, px_str, sig.reason)
        self.risk.record(sig)
        realized = self.ledger.record_fill(sig.symbol, sig.side, sig.quantity or 0, ref_price)
        held = self.positions.get(sig.symbol, 0)
        delta = (sig.quantity or 0) * (1 if sig.side == "BUY" else -1)
        self.positions[sig.symbol] = max(held + delta, 0)
        if sig.side == "BUY":
            self.strategy.set_entry(sig.symbol, ref_price)
        pnl = f" 실현 {realized:+.0f}" if sig.side == "SELL" else ""
        await self.notify.send(
            f"[모의] {sig.side} {sig.symbol} qty={sig.quantity} {order_type} {px_str}{pnl} | {sig.reason}", "info",
            dedup_key=f"dry-{sig.symbol}-{sig.side}", dedup_sec=10)

    async def _pretrade_ok(self, sig: Signal, ref_price: float, currency: str) -> bool:
        try:
            if sig.side == "BUY" and sig.quantity is not None:
                res = _result(await self.client.get_buying_power(currency)) or {}
                bp = _num(res.get("cashBuyingPower"))
                if ref_price * sig.quantity > bp:
                    log.info("매수가능금액 부족 %s: 필요 %.0f > 가능 %.0f",
                             sig.symbol, ref_price * sig.quantity, bp)
                    await self.notify.send(f"매수가능금액 부족 {sig.symbol}", "warn",
                                           dedup_key=f"bp-{sig.symbol}", dedup_sec=120)
                    return False
            if sig.side == "SELL" and sig.quantity is not None:
                res = _result(await self.client.get_sellable_quantity(sig.symbol)) or {}
                sellable = int(_num(res.get("sellableQuantity")))
                if sig.quantity > sellable:
                    log.info("매도가능수량 부족 %s: %s > %s", sig.symbol, sig.quantity, sellable)
                    return False
        except ApiError as e:
            log.warning("사전검사 실패(%s) → 보수적으로 주문 보류: %s", sig.symbol, e)
            return False
        return True

    # ── 주문 체결 추적 루프 ──
    async def _order_loop(self) -> None:
        while not self._stop.is_set():
            if not self.cfg.dry_run:
                try:
                    await self._sync_holdings()
                    await self._poll_orders()
                    self.orders.prune()
                except Exception as e:
                    log.exception("order loop 예외")
                    await self.notify.send(f"order loop 예외: {e}", "error",
                                           dedup_key="order-exc", dedup_sec=120)
            await self._sleep(max(self.cfg.order_poll_interval_sec, 1.0))

    async def _poll_orders(self) -> None:
        for oid in self.orders.open_ids():
            try:
                rec = self.orders.update(_result(await self.client.get_order(oid)) or {})
            except ApiError as e:
                log.warning("주문 조회 실패 %s: %s", oid, e)
                continue
            if rec is None:
                continue
            await self._record_fills(rec)               # 부분/전체 체결 증분 원장 기록
            if rec.status in TERMINAL and not rec.terminal_notified:
                rec.terminal_notified = True
                await self._on_terminal(rec)

    async def _record_fills(self, rec) -> None:
        """부분체결 포함 새로 체결된 증분(delta)만 원장에 기록. 부분→취소도 체결분 정확 반영."""
        delta = rec.filled_qty - rec.last_recorded_qty
        if delta <= 0:
            return
        realized = self.ledger.record_fill(rec.symbol, rec.side, delta, rec.avg_fill or 0.0)
        rec.last_recorded_qty = rec.filled_qty
        rec.realized_pnl += realized
        if rec.side == "BUY" and rec.avg_fill:
            self.strategy.set_entry(rec.symbol, rec.avg_fill)       # 실체결 평단으로 보정(부분체결도)
        if rec.status not in TERMINAL:                              # 부분체결 통지(완료는 _on_terminal)
            pnl = f" 실현 {realized:+.0f}" if rec.side == "SELL" else ""
            await self.notify.send(
                f"부분체결 {rec.side} {rec.symbol} +{delta}주(누적 {rec.filled_qty}/{rec.qty}) @ {rec.avg_fill}{pnl}",
                "info", dedup_key=f"partial-{rec.symbol}", dedup_sec=5)

    async def _on_terminal(self, rec) -> None:
        if rec.status == "FILLED":
            if rec.side == "SELL":
                self.strategy.clear(rec.symbol)
            pnl = f" 실현 {rec.realized_pnl:+.0f}" if rec.side == "SELL" else ""
            await self.notify.send(
                f"체결완료 {rec.side} {rec.symbol} {rec.filled_qty}주 @ {rec.avg_fill}{pnl}", "info")
        else:
            await self.notify.send(f"주문 {rec.status} {rec.side} {rec.symbol}", "warn",
                                   dedup_key=f"term-{rec.symbol}", dedup_sec=30)

    # ── 하트비트 ──
    async def _heartbeat_loop(self) -> None:
        while not self._stop.is_set():
            await self.notify.heartbeat_ping()
            await self._sleep(max(self.cfg.heartbeat_interval_sec, 30.0))

    # ── 라이프사이클 ──
    async def run(self) -> None:
        await self.startup_sync()
        mode = "DRY_RUN(모의)" if self.cfg.dry_run else "LIVE(실거래)"
        log.info("봇 시작 [%s] 전략=%s 종목=%s", mode, type(self.strategy).__name__, self.cfg.watch_symbols)
        await self.notify.send(
            f"봇 시작 [{mode}] 전략={type(self.strategy).__name__} "
            f"종목={','.join(self.cfg.watch_symbols)} 보유={self.positions or '없음'}",
            "warn" if not self.cfg.dry_run else "info")
        try:
            await asyncio.gather(self._trading_loop(), self._order_loop(), self._heartbeat_loop())
        finally:
            await self.notify.send("봇 종료 (프로세스 중단)", "warn")

    def stop(self) -> None:
        self._stop.set()

    async def aclose(self) -> None:
        await self.client.aclose()
        await self.notify.aclose()
