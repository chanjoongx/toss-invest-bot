"""리스크 가드 검증 — 특히 '청산(SELL)은 캡을 우회한다'는 핵심 불변식."""
from __future__ import annotations

import pytest

from bot.strategy import Signal


@pytest.fixture
def make_guard(monkeypatch, tmp_path):
    """env 를 지정해 RiskGuard 를 만든다. 상태/KILL 파일은 tmp 로 격리."""

    def _make(**env):
        monkeypatch.setattr("bot.risk.STATE_FILE", tmp_path / "risk.json")
        monkeypatch.setattr("bot.risk.KILL_FILE", tmp_path / "KILL")
        defaults = {
            "MAX_ORDERS_PER_DAY": "3", "PER_SYMBOL_COOLDOWN_SEC": "0",
            "MAX_NOTIONAL_PER_ORDER": "100000", "MAX_NOTIONAL_USD": "200",
            "MAX_SHARES_PER_SYMBOL": "10",
        }
        defaults.update(env)
        for k, v in defaults.items():
            monkeypatch.setenv(k, v)
        from bot.config import Config
        from bot.risk import RiskGuard
        return RiskGuard(Config())

    return _make


def _buy(sym="005930", qty=1):
    return Signal(sym, "BUY", "MARKET", quantity=qty)


def _sell(sym="005930", qty=1):
    return Signal(sym, "SELL", "MARKET", quantity=qty)


def test_buy_allowed_within_limits(make_guard):
    ok, reason = make_guard().check(_buy(), 70000, 0, "KRW")
    assert ok and reason == "ok"


def test_sell_bypasses_all_caps(make_guard):
    g = make_guard(MAX_ORDERS_PER_DAY="1")
    g.record(_buy())
    g.record(_buy())                                       # 일일 한도 초과 상태
    assert not g.check(_buy(), 70000, 0, "KRW")[0]         # 매수는 막힘
    ok, reason = g.check(_sell(qty=100), 999999, 100, "KRW")  # 큰 수량·금액이어도
    assert ok and reason == "exit"                         # 매도(청산)는 통과


def test_daily_order_cap_blocks_buy(make_guard):
    g = make_guard(MAX_ORDERS_PER_DAY="2")
    g.record(_buy())
    g.record(_buy())
    assert not g.check(_buy(), 70000, 0, "KRW")[0]


def test_notional_cap_krw_and_usd(make_guard):
    g = make_guard()
    assert not g.check(_buy(qty=2), 60000, 0, "KRW")[0]    # 120000 > 100000
    assert g.check(_buy(qty=1), 60000, 0, "KRW")[0]
    assert not g.check(_buy("AAPL", 2), 150, 0, "USD")[0]  # 300 > 200
    assert g.check(_buy("AAPL", 1), 150, 0, "USD")[0]


def test_shares_cap(make_guard):
    g = make_guard()
    assert not g.check(_buy(qty=5), 100, 8, "KRW")[0]      # 8+5 > 10
    assert g.check(_buy(qty=2), 100, 8, "KRW")[0]          # 8+2 = 10 ok


def test_cooldown_blocks_rapid_buys(make_guard):
    g = make_guard(PER_SYMBOL_COOLDOWN_SEC="100")
    g.record(_buy())
    assert not g.check(_buy(), 70000, 0, "KRW")[0]         # 쿨다운 중


def test_kill_switch_blocks_everything(make_guard, tmp_path):
    g = make_guard()
    (tmp_path / "KILL").write_text("")
    assert g.killed()
    assert not g.check(_sell(), 70000, 1, "KRW")[0]        # 청산도 KILL 앞에선 정지
    assert not g.check(_buy(), 70000, 0, "KRW")[0]


def test_persistence_across_restart(make_guard):
    g = make_guard(MAX_ORDERS_PER_DAY="100")
    g.record(_buy())
    g.record(_buy())
    from bot.config import Config
    from bot.risk import RiskGuard
    g2 = RiskGuard(Config())                               # STATE_FILE 은 여전히 tmp
    assert g2._orders_today == 2
