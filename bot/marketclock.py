"""장 운영시간 게이팅 — market-calendar 로 현재 거래 가능한 세션인지 판단.

응답(result)에는 previousBusinessDay / today / nextBusinessDay 가 모두 들어있고, 각 세션은
`startTime`/`endTime`(ISO, +09:00) 를 가집니다. 미국 정규장은 한국시간 밤~다음날 새벽으로
자정을 넘기므로, 세 날짜의 세션 윈도우를 모두 모아 절대시각으로 포함 여부를 판정합니다.

세션 키: KR = preMarket·regularMarket·afterMarket / US = dayMarket·preMarket·regularMarket·afterMarket
기본 허용 세션은 regularMarket(정규장) 뿐이며 .env(KR_SESSIONS / US_SESSIONS)로 조정합니다.
"""
from __future__ import annotations

import logging
from datetime import datetime

from .config import is_kr_symbol, now_kst

log = logging.getLogger("bot.clock")

Window = tuple[str, datetime, datetime]   # (session_name, start, end)


def _collect_sessions(node, parent_key: str, out: list) -> None:
    """startTime/endTime 를 가진 모든 하위 객체를 (직속 키, start, end)로 수집(재귀)."""
    if isinstance(node, dict):
        if "startTime" in node and "endTime" in node:
            out.append((parent_key, node.get("startTime"), node.get("endTime")))
        for k, v in node.items():
            _collect_sessions(v, k, out)
    elif isinstance(node, list):
        for v in node:
            _collect_sessions(v, parent_key, out)


def parse_windows(result: dict) -> list[Window]:
    raw: list[tuple] = []
    _collect_sessions(result, "", raw)
    windows: list[Window] = []
    for name, s, e in raw:
        if not s or not e:
            continue
        try:
            windows.append((name, datetime.fromisoformat(s), datetime.fromisoformat(e)))
        except ValueError:
            continue
    return windows


def market_of(symbol: str) -> str:
    return "KR" if is_kr_symbol(symbol) else "US"


class MarketClock:
    def __init__(self, client, kr_sessions: list[str], us_sessions: list[str]):
        self._client = client
        self._allowed = {"KR": set(kr_sessions), "US": set(us_sessions)}
        self._windows: dict[str, list[Window]] = {"KR": [], "US": []}
        self._date: dict[str, str | None] = {"KR": None, "US": None}

    async def _ensure(self, market: str) -> None:
        today = now_kst().date().isoformat()
        if self._date[market] == today and self._windows[market]:
            return
        try:
            payload = await self._client.get_market_calendar(market)
            result = (payload or {}).get("result", {}) if isinstance(payload, dict) else {}
            self._windows[market] = parse_windows(result)
            self._date[market] = today
            log.info("%s 캘린더 갱신: 세션 %d개", market, len(self._windows[market]))
        except Exception as e:  # 캘린더 실패 시 진입은 보류(보수적)
            log.warning("%s 캘린더 조회 실패: %s", market, e)

    async def session_now(self, market: str) -> str | None:
        await self._ensure(market)
        now = now_kst()
        for name, s, e in self._windows[market]:
            if s <= now <= e:
                return name
        return None

    async def is_tradeable(self, symbol: str) -> tuple[bool, str]:
        """해당 종목을 지금 (허용 세션 안에서) 매매할 수 있는지. (가능여부, 세션/사유)."""
        market = market_of(symbol)
        sess = await self.session_now(market)
        if sess is None:
            return False, "장마감"
        if sess not in self._allowed[market]:
            return False, f"{sess}(비허용세션)"
        return True, sess

    async def minutes_to_close(self, symbol: str) -> float | None:
        """현재 세션 종료까지 남은 분. 세션 밖이면 None. (EOD 자동청산 판정용)"""
        market = market_of(symbol)
        await self._ensure(market)
        now = now_kst()
        for _name, s, e in self._windows[market]:
            if s <= now <= e:
                return (e - now).total_seconds() / 60.0
        return None
