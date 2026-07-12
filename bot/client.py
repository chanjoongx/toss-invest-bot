"""토스증권 Open API REST 클라이언트.

⚠️ 주의: 공개 문서(overview.md / api-reference)에서 엔드포인트·인증·레이트리밋은 확인했지만
일부 요청 파라미터명과 응답 필드명은 문서에 truncate 되어 있습니다. 아래 메서드는 문서 기준의
'합리적 추정'이며, 정본인 openapi.json 으로 확인 후 필요시 키 이름을 조정하세요:
  https://openapi.tossinvest.com/openapi-docs/latest/openapi.json
discover() 헬퍼로 실제 응답 원형을 찍어보고 맞추면 됩니다.
"""
from __future__ import annotations

import asyncio
import logging
import random
import uuid

import httpx

from .auth import AuthManager
from .config import Config
from .ratelimit import build_limiters

log = logging.getLogger("bot.client")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, request_id: str = ""):
        super().__init__(f"[{status}] {code}: {message} (requestId={request_id})")
        self.status, self.code, self.message, self.request_id = status, code, message, request_id


class TossClient:
    def __init__(self, cfg: Config):
        self._cfg = cfg
        self._http = httpx.AsyncClient(base_url=cfg.base_url, timeout=cfg.request_timeout_sec)
        self._limiters = build_limiters()
        self.auth = AuthManager(self._http, cfg, self._limiters["AUTH"])
        # 엣지(CloudFront/WAF) 403 차단 감지 시 전 엔드포인트 공통 휴지(서킷 브레이커) 만료 시각.
        self._edge_block_until = 0.0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    # ── 공용 요청 래퍼 (레이트리밋 + 401 재발급 + 429 백오프) ──────────────
    async def _request(
        self, method: str, path: str, group: str,
        *, params=None, json=None, data=None, auth=True, account=False,
    ):
        for attempt in range(self._cfg.max_retries + 1):
            await self._wait_edge_cooldown()
            await self._limiters[group].acquire()
            headers: dict[str, str] = {}
            if auth:
                headers["Authorization"] = f"Bearer {await self.auth.token()}"
            if account:
                if not self._cfg.account_seq:
                    raise SystemExit("TOSS_ACCOUNT_SEQ 미설정 — 계좌/주문 API 호출 불가.")
                headers["X-Tossinvest-Account"] = self._cfg.account_seq

            resp = await self._http.request(method, path, params=params, json=json, data=data, headers=headers)

            if resp.status_code == 401 and auth and attempt == 0:
                self.auth.invalidate()  # 토큰 만료 추정 → 1회 재발급 후 재시도
                continue
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", 0) or 0)
                backoff = retry_after if retry_after > 0 else min(2 ** attempt, 8)
                backoff += random.uniform(0, 0.3)  # jitter
                log.warning("429 rate-limited (%s) → %.2fs 대기 후 재시도", group, backoff)
                await asyncio.sleep(backoff)
                continue
            if resp.status_code == 403 and self._is_edge_block(resp):
                # 토스 본서버 403(IP 미허용·권한)은 JSON → 아래 _raise 로 노출.
                # 여긴 CloudFront/WAF 의 HTML 차단(비정상부하 신호)만 처리: 전 엔드포인트 동시 휴지로
                # 풀레이트 재시도(차단 연장 위험)를 끊는다. 429 보다 더 긴 백오프.
                backoff = min(5 * (2 ** attempt), 60) + random.uniform(0, 0.5)
                self._edge_block_until = max(
                    self._edge_block_until, asyncio.get_running_loop().time() + backoff)
                log.error("403 엣지 차단(WAF/CloudFront) 추정 (%s) → %.1fs 전역 쿨다운 후 재시도", group, backoff)
                await asyncio.sleep(backoff)
                continue
            if resp.status_code >= 400:
                self._raise(resp)
            return resp.json() if resp.content else {}
        raise ApiError(429, "rate-limit-exceeded", f"{group} 재시도 한도 초과")

    @staticmethod
    def _raise(resp: httpx.Response):
        try:
            b = resp.json()
        except Exception:
            b = {}
        # 에러 envelope 는 {"error": {requestId, code, message, data}} 중첩 구조.
        err = b.get("error", b) if isinstance(b, dict) else {}
        raise ApiError(resp.status_code, err.get("code", "unknown"),
                       err.get("message", resp.text), err.get("requestId", ""))

    async def _wait_edge_cooldown(self) -> None:
        """엣지(WAF) 차단 쿨다운이 걸려 있으면 모든 요청을 함께 대기시켜 부하를 끊는다."""
        delay = self._edge_block_until - asyncio.get_running_loop().time()
        if delay > 0:
            await asyncio.sleep(min(delay, 60))

    @staticmethod
    def _is_edge_block(resp: httpx.Response) -> bool:
        """403 이 토스 본서버(JSON envelope)인지 엣지 차단(HTML 페이지)인지 구분.

        본서버 403(IP 미허용·권한)은 JSON 이라 정상 에러로 raise 하고,
        CloudFront/WAF 의 HTML 차단 페이지만 백오프(서킷 브레이커) 대상으로 본다.
        """
        if "json" in resp.headers.get("content-type", "").lower():
            return False
        body = resp.text[:512].lower()
        return any(m in body for m in
                   ("cloudfront", "request could not be satisfied", "request blocked", "<html"))

    # ── Market Data · Stock Info · Market Info (토큰만 필요) ────────────────
    async def get_prices(self, symbols: list[str]):
        # 최대 200건, 쉼표 구분. 응답: result[].{symbol, lastPrice, currency, timestamp}
        return await self._request("GET", "/api/v1/prices", "MARKET_DATA",
                                   params={"symbols": ",".join(symbols)}, auth=True)

    async def get_orderbook(self, symbol: str):
        return await self._request("GET", "/api/v1/orderbook", "MARKET_DATA", params={"symbol": symbol}, auth=True)

    async def get_trades(self, symbol: str):
        return await self._request("GET", "/api/v1/trades", "MARKET_DATA", params={"symbol": symbol}, auth=True)

    async def get_price_limits(self, symbol: str):
        return await self._request("GET", "/api/v1/price-limits", "MARKET_DATA", params={"symbol": symbol}, auth=True)

    async def get_candles(self, symbol: str, interval: str = "1m", count: int = 100,
                          before: str | None = None, adjusted: bool = True):
        # interval 은 '1m' | '1d' 만 허용. 응답: result.candles[], result.nextBefore
        params: dict = {"symbol": symbol, "interval": interval, "count": count, "adjusted": adjusted}
        if before:
            params["before"] = before
        return await self._request("GET", "/api/v1/candles", "MARKET_DATA_CHART", params=params, auth=True)

    async def get_stocks(self, symbols: list[str]):
        return await self._request("GET", "/api/v1/stocks", "STOCK",
                                   params={"symbols": ",".join(symbols)}, auth=True)

    async def get_stock_warnings(self, symbol: str):
        return await self._request("GET", f"/api/v1/stocks/{symbol}/warnings", "STOCK", auth=True)

    async def get_exchange_rate(self):
        return await self._request("GET", "/api/v1/exchange-rate", "MARKET_INFO", auth=True)

    async def get_market_calendar(self, country: str):
        # country: 'KR' | 'US'
        return await self._request("GET", f"/api/v1/market-calendar/{country}", "MARKET_INFO", auth=True)

    # ── Account & Asset (계좌 헤더 필요, 단 accounts 는 토큰만) ──────────────
    async def get_accounts(self):
        # 응답: result[].{accountNo, accountSeq(int), accountType}. accountSeq 를 X-Tossinvest-Account 로 사용.
        return await self._request("GET", "/api/v1/accounts", "ACCOUNT", auth=True, account=False)

    async def get_holdings(self, symbol: str | None = None):
        # 응답: result.items[].{symbol, name, quantity, lastPrice, averagePurchasePrice, ...} + 합산 평가
        params = {"symbol": symbol} if symbol else None
        return await self._request("GET", "/api/v1/holdings", "ASSET", params=params, auth=True, account=True)

    async def get_buying_power(self, currency: str = "KRW"):
        # currency('KRW'|'USD') 필수. 응답: result.{currency, cashBuyingPower}
        return await self._request("GET", "/api/v1/buying-power", "ORDER_INFO",
                                   params={"currency": currency}, auth=True, account=True)

    async def get_sellable_quantity(self, symbol: str):
        # 응답: result.sellableQuantity
        return await self._request("GET", "/api/v1/sellable-quantity", "ORDER_INFO",
                                   params={"symbol": symbol}, auth=True, account=True)

    async def get_commissions(self):
        return await self._request("GET", "/api/v1/commissions", "ORDER_INFO", auth=True, account=True)

    # ── Orders ────────────────────────────────────────────────────────────
    async def place_order(
        self, *, symbol: str, side: str, order_type: str,
        quantity: int | None = None, order_amount: str | float | None = None,
        price: str | float | None = None, time_in_force: str | None = None,
        client_order_id: str | None = None, confirm_high_value: bool = False,
    ):
        # 요청 본문은 oneOf:
        #  (A) 수량주문(KR/US, LIMIT/MARKET): quantity 필수, price(LIMIT), timeInForce(DAY/CLS)
        #  (B) 금액주문(US, MARKET 전용): orderAmount 필수
        if (quantity is None) == (order_amount is None):
            raise ValueError("quantity 와 orderAmount 중 정확히 하나만 지정해야 합니다.")
        if order_amount is not None and order_type != "MARKET":
            raise ValueError("금액주문(orderAmount)은 orderType=MARKET 만 허용됩니다 (US 정규장).")
        body: dict = {"symbol": symbol, "side": side, "orderType": order_type,
                      "clientOrderId": client_order_id or uuid.uuid4().hex}
        if quantity is not None:
            body["quantity"] = str(quantity)
            if price is not None:
                body["price"] = str(price)
            if time_in_force:
                body["timeInForce"] = time_in_force
        else:
            body["orderAmount"] = str(order_amount)
        if confirm_high_value:
            body["confirmHighValueOrder"] = True  # 주문금액 1억원 이상 시 필수
        return await self._request("POST", "/api/v1/orders", "ORDER", json=body, auth=True, account=True)

    async def modify_order(self, order_id: str, *, order_type: str,
                           price: str | float | None = None, quantity: int | None = None,
                           confirm_high_value: bool = False):
        body: dict = {"orderType": order_type}  # orderType 필수
        if price is not None:
            body["price"] = str(price)
        if quantity is not None:
            body["quantity"] = str(quantity)
        if confirm_high_value:
            body["confirmHighValueOrder"] = True
        return await self._request("POST", f"/api/v1/orders/{order_id}/modify", "ORDER", json=body,
                                   auth=True, account=True)

    async def cancel_order(self, order_id: str):
        return await self._request("POST", f"/api/v1/orders/{order_id}/cancel", "ORDER",
                                   auth=True, account=True)

    async def get_order(self, order_id: str):
        # 응답: result.{orderId, status, quantity, price, execution{filledQuantity, averageFilledPrice, ...}}
        return await self._request("GET", f"/api/v1/orders/{order_id}", "ORDER_HISTORY", auth=True, account=True)

    async def list_orders(self, *, status: str = "OPEN", symbol: str | None = None,
                          cursor: str | None = None, limit: int = 20,
                          date_from: str | None = None, date_to: str | None = None):
        # status 필수(OPEN|CLOSED). 단 CLOSED 는 현재 미지원(closed-not-supported).
        # 응답: result.{orders[], nextCursor, hasNext}
        if status == "CLOSED":
            raise ValueError("status=CLOSED 는 현재 미지원입니다. 종료 주문은 get_order(orderId)로 개별 조회하세요.")
        params: dict = {"status": status, "limit": limit}
        for k, v in (("symbol", symbol), ("cursor", cursor), ("from", date_from), ("to", date_to)):
            if v is not None:
                params[k] = v
        return await self._request("GET", "/api/v1/orders", "ORDER_HISTORY", params=params, auth=True, account=True)
