"""공용 테스트 픽스처/페이크 — 실 API·네트워크 없이 엔진/전략 로직을 검증한다."""
from __future__ import annotations

import pytest

from bot.bars import Bar


class FakeClient:
    """place_order 호출을 기록하는 가짜 클라이언트. 실 클라이언트의 불변식을 assert 로 강제."""

    def __init__(self) -> None:
        self.placed: list[dict] = []

    async def place_order(self, **kw):
        # quantity 와 order_amount 는 정확히 하나만
        assert (kw.get("quantity") is None) != (kw.get("order_amount") is None), kw
        if kw.get("order_type") == "MARKET":
            assert kw.get("price") is None, "MARKET 에는 price 를 보내면 안 됨"
        self.placed.append(kw)
        return {"result": {"orderId": f"OID-{len(self.placed)}"}}

    async def aclose(self):
        pass


class FakeClock:
    def __init__(self, sess, ok: bool = True):
        self.sess, self.ok = sess, ok

    async def is_tradeable(self, symbol):
        return self.ok, self.sess


class FakeNotify:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    async def send(self, text, level="info", **kw):
        self.messages.append((level, text))

    async def heartbeat_ping(self):
        pass

    async def aclose(self):
        pass


@pytest.fixture
def make_engine(monkeypatch, tmp_path):
    """세션명을 받아 Fake 로 배선된 Engine 을 만든다. 리스크 상태/KILL 은 tmp 로 격리."""
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("PRETRADE_CHECKS", "false")
    monkeypatch.setenv("EXTENDED_USE_LIMIT", "true")
    monkeypatch.setenv("LIMIT_SLIP_TICKS", "0")
    monkeypatch.setenv("WATCH_SYMBOLS", "005930,AAPL")
    monkeypatch.setenv("TOSS_CLIENT_ID", "test")
    monkeypatch.setenv("TOSS_CLIENT_SECRET", "test")
    monkeypatch.setattr("bot.risk.STATE_FILE", tmp_path / "risk.json")
    monkeypatch.setattr("bot.risk.KILL_FILE", tmp_path / "KILL")
    monkeypatch.setattr("bot.engine.LEDGER_FILE", tmp_path / "trades.jsonl")
    monkeypatch.setattr("bot.engine.PAPER_LEDGER_FILE", tmp_path / "paper.jsonl")

    def _make(sess, ok: bool = True):
        from bot.config import Config
        from bot.engine import Engine

        eng = Engine(Config())
        eng.client = FakeClient()
        eng.clock = FakeClock(sess, ok)
        eng.notify = FakeNotify()
        return eng

    return _make


@pytest.fixture
def make_bars():
    """종가(+선택 고가/저가) 리스트 → Bar 리스트."""

    def _make(closes, highs=None, lows=None):
        out = []
        for i, c in enumerate(closes):
            hi = c if highs is None else highs[i]
            lo = c if lows is None else lows[i]
            out.append(Bar(i, c, hi, lo, c))
        return out

    return _make
