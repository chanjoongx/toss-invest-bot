"""장 세션 게이팅 검증 — 캘린더 파싱 + 허용/비허용/장외 판정."""
from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import bot.marketclock as mc
from bot.marketclock import MarketClock, market_of, parse_windows

KST = ZoneInfo("Asia/Seoul")


class FakeCalClient:
    def __init__(self, payload):
        self.payload = payload

    async def get_market_calendar(self, market):
        return self.payload


def _payload(sessions):
    today = {name: {"startTime": s, "endTime": e} for name, (s, e) in sessions.items()}
    return {"result": {"today": today}}


def test_market_of():
    assert market_of("005930") == "KR"
    assert market_of("AAPL") == "US"


def test_parse_windows_collects_nested_sessions():
    result = {"today": {"regularMarket": {"startTime": "2026-06-05T09:00:00+09:00",
                                          "endTime": "2026-06-05T15:30:00+09:00"}}}
    wins = parse_windows(result)
    assert [w[0] for w in wins] == ["regularMarket"]
    _, start, end = wins[0]
    assert start < end


def test_is_tradeable_inside_regular(monkeypatch):
    clock = MarketClock(
        FakeCalClient(_payload({"regularMarket": ("2026-06-05T09:00:00+09:00", "2026-06-05T15:30:00+09:00")})),
        ["regularMarket"], ["regularMarket"])
    monkeypatch.setattr(mc, "now_kst", lambda: datetime(2026, 6, 5, 10, 0, tzinfo=KST))
    ok, sess = asyncio.run(clock.is_tradeable("005930"))
    assert ok and sess == "regularMarket"


def test_is_tradeable_outside_hours(monkeypatch):
    clock = MarketClock(
        FakeCalClient(_payload({"regularMarket": ("2026-06-05T09:00:00+09:00", "2026-06-05T15:30:00+09:00")})),
        ["regularMarket"], ["regularMarket"])
    monkeypatch.setattr(mc, "now_kst", lambda: datetime(2026, 6, 5, 16, 0, tzinfo=KST))
    ok, sess = asyncio.run(clock.is_tradeable("005930"))
    assert not ok and sess == "장마감"


def test_is_tradeable_disallowed_session(monkeypatch):
    clock = MarketClock(
        FakeCalClient(_payload({
            "preMarket": ("2026-06-05T08:00:00+09:00", "2026-06-05T09:00:00+09:00"),
            "regularMarket": ("2026-06-05T09:00:00+09:00", "2026-06-05T15:30:00+09:00"),
        })),
        ["regularMarket"], ["regularMarket"])  # preMarket 은 비허용
    monkeypatch.setattr(mc, "now_kst", lambda: datetime(2026, 6, 5, 8, 30, tzinfo=KST))
    ok, sess = asyncio.run(clock.is_tradeable("005930"))
    assert not ok and "preMarket" in sess
