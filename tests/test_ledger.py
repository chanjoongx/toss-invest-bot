"""트레이드 원장 검증 — 평균원가 실현손익, 부분청산, 통화분리, 영속, 시드."""
from __future__ import annotations

import pytest

from bot.ledger import Ledger


def test_roundtrip_profit(tmp_path):
    led = Ledger(path=tmp_path / "t.jsonl")
    assert led.record_fill("005930", "BUY", 10, 1000.0) == 0.0
    assert led.record_fill("005930", "SELL", 10, 1100.0) == pytest.approx(1000.0)  # (1100-1000)*10
    assert led.daily_realized("KRW") == pytest.approx(1000.0)


def test_average_cost_basis(tmp_path):
    led = Ledger(path=tmp_path / "t.jsonl")
    led.record_fill("005930", "BUY", 10, 1000.0)
    led.record_fill("005930", "BUY", 10, 1200.0)                     # 평단 1100
    assert led.record_fill("005930", "SELL", 20, 1150.0) == pytest.approx((1150 - 1100) * 20)


def test_partial_sells(tmp_path):
    led = Ledger(path=tmp_path / "t.jsonl")
    led.record_fill("005930", "BUY", 10, 1000.0)
    assert led.record_fill("005930", "SELL", 4, 1100.0) == pytest.approx(400.0)
    assert led.record_fill("005930", "SELL", 6, 900.0) == pytest.approx(-600.0)
    assert led.daily_realized("KRW") == pytest.approx(-200.0)


def test_currency_is_split(tmp_path):
    led = Ledger(path=tmp_path / "t.jsonl")
    led.record_fill("AAPL", "BUY", 2, 100.0)
    led.record_fill("AAPL", "SELL", 2, 110.0)
    assert led.daily_realized("USD") == pytest.approx(20.0)
    assert led.daily_realized("KRW") == 0.0


def test_unknown_basis_sell_is_zero(tmp_path):
    led = Ledger(path=tmp_path / "t.jsonl")
    assert led.record_fill("005930", "SELL", 5, 1100.0) == 0.0       # 매입 기록 없음 → 0


def test_seed_position_sets_basis(tmp_path):
    led = Ledger(path=tmp_path / "t.jsonl")
    led.seed_position("005930", 5, 1000.0)
    assert led.record_fill("005930", "SELL", 5, 1100.0) == pytest.approx(500.0)


def test_persistence_reloads_daily_realized(tmp_path):
    p = tmp_path / "t.jsonl"
    led = Ledger(path=p)
    led.record_fill("005930", "BUY", 10, 1000.0)
    led.record_fill("005930", "SELL", 10, 1050.0)                    # +500
    led2 = Ledger(path=p)                                            # 재시작
    assert led2.daily_realized("KRW") == pytest.approx(500.0)
