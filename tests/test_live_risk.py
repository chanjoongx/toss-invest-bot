"""라이브 리스크 신규 기능 — 일일 손실限(진입 차단·청산 통과) + 위험기반 포지션 사이징."""
from __future__ import annotations

import asyncio

import pytest

from bot.strategy import Signal


# ── 1. RiskGuard 일일 손실限 (단위) ──────────────────────────────────────
@pytest.fixture
def make_guard(monkeypatch, tmp_path):
    def _make(**env):
        monkeypatch.setattr("bot.risk.STATE_FILE", tmp_path / "risk.json")
        monkeypatch.setattr("bot.risk.KILL_FILE", tmp_path / "KILL")
        for k, v in {"MAX_ORDERS_PER_DAY": "100", "PER_SYMBOL_COOLDOWN_SEC": "0",
                     "MAX_NOTIONAL_PER_ORDER": "100000000", "MAX_NOTIONAL_USD": "100000",
                     "MAX_SHARES_PER_SYMBOL": "100", **env}.items():
            monkeypatch.setenv(k, v)
        from bot.config import Config
        from bot.risk import RiskGuard
        return RiskGuard(Config())

    return _make


def test_daily_loss_limit_blocks_buy_allows_sell(make_guard):
    g = make_guard(MAX_DAILY_LOSS_KRW="1000")
    buy = Signal("005930", "BUY", "MARKET", quantity=1)
    sell = Signal("005930", "SELL", "MARKET", quantity=1)
    assert g.check(buy, 70000, 0, "KRW", daily_realized=-500)[0]        # 여유 → 통과
    assert not g.check(buy, 70000, 0, "KRW", daily_realized=-1500)[0]   # 한도 초과 → 매수 차단
    assert g.check(sell, 70000, 1, "KRW", daily_realized=-99999)[0]     # 청산은 항상 통과


def test_daily_loss_limit_disabled_by_default(make_guard):
    g = make_guard()  # MAX_DAILY_LOSS_KRW=0 → 비활성
    assert g.check(Signal("005930", "BUY", "MARKET", quantity=1), 70000, 0, "KRW", daily_realized=-999999)[0]


def test_daily_loss_limit_per_currency(make_guard):
    g = make_guard(MAX_DAILY_LOSS_USD="100")
    buy = Signal("AAPL", "BUY", "MARKET", quantity=1)
    assert not g.check(buy, 150, 0, "USD", daily_realized=-200)[0]
    assert g.check(buy, 150, 0, "USD", daily_realized=-50)[0]


# ── 2. 엔진 위험기반 사이징 + 일일 손실 정지 + 원장 (통합) ────────────────
def test_risk_sizing_caps_at_max_shares(make_engine, monkeypatch):
    monkeypatch.setenv("POSITION_SIZING", "risk")
    monkeypatch.setenv("RISK_PER_TRADE_KRW", "10000")
    eng = make_engine("regularMarket")
    eng.strategy._state("005930").atr_val = 50.0     # 손절폭 1.0*50=50 → 200주지만 max_shares(10) 캡
    asyncio.run(eng._execute(Signal("005930", "BUY", "MARKET", quantity=1), 1000.0, "KRW"))
    assert eng.client.placed[0]["quantity"] == 10


def test_risk_sizing_falls_back_without_atr(make_engine, monkeypatch):
    monkeypatch.setenv("POSITION_SIZING", "risk")
    monkeypatch.setenv("RISK_PER_TRADE_KRW", "10000")
    eng = make_engine("regularMarket")                # ATR 없음 → STRATEGY_LOT(1) 폴백
    asyncio.run(eng._execute(Signal("005930", "BUY", "MARKET", quantity=1), 1000.0, "KRW"))
    assert eng.client.placed[0]["quantity"] == 1


def test_engine_daily_loss_halt_blocks_buy_not_sell(make_engine, monkeypatch):
    monkeypatch.setenv("MAX_DAILY_LOSS_KRW", "1000")
    eng = make_engine("regularMarket")
    eng.ledger._realized["KRW"] = -1500.0             # 오늘 실현손실 -1500
    asyncio.run(eng._execute(Signal("005930", "BUY", "MARKET", quantity=1), 70000.0, "KRW"))
    assert eng.client.placed == []                    # 손실限 → 신규 매수 차단
    eng.positions["005930"] = 1
    asyncio.run(eng._execute(Signal("005930", "SELL", "MARKET", quantity=1), 70000.0, "KRW"))
    assert len(eng.client.placed) == 1 and eng.client.placed[0]["side"] == "SELL"  # 청산은 통과


def test_engine_records_realized_pnl_in_paper(make_engine, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "true")             # 모의(paper) 모드
    eng = make_engine("regularMarket")
    asyncio.run(eng._execute(Signal("005930", "BUY", "MARKET", quantity=1), 1000.0, "KRW"))
    asyncio.run(eng._execute(Signal("005930", "SELL", "MARKET", quantity=1), 1100.0, "KRW"))
    assert eng.ledger.daily_realized("KRW") == pytest.approx(100.0)
