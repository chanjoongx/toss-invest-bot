"""틱→1분봉 집계 검증."""
from __future__ import annotations

from datetime import UTC, datetime

from bot.bars import BarBuilder, minute_key


def test_minute_key_buckets_by_minute():
    a = datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC)
    b = datetime(2026, 6, 5, 10, 0, 59, tzinfo=UTC)
    c = datetime(2026, 6, 5, 10, 1, 0, tzinfo=UTC)
    assert minute_key(a) == minute_key(b)
    assert minute_key(c) == minute_key(a) + 1


def test_barbuilder_aggregates_ohlc_and_emits_on_rollover():
    bb = BarBuilder()
    t0 = datetime(2026, 6, 5, 10, 0, 0, tzinfo=UTC)
    t0b = datetime(2026, 6, 5, 10, 0, 20, tzinfo=UTC)
    t0c = datetime(2026, 6, 5, 10, 0, 40, tzinfo=UTC)
    t1 = datetime(2026, 6, 5, 10, 1, 5, tzinfo=UTC)

    assert bb.update(100.0, t0) is None       # 첫 틱 → 봉 시작
    assert bb.update(110.0, t0b) is None       # 같은 분 → 고가 갱신
    assert bb.update(90.0, t0c) is None        # 같은 분 → 저가 갱신
    done = bb.update(105.0, t1)                # 분 바뀜 → 직전 봉 완성 반환
    assert done is not None
    assert (done.open, done.high, done.low, done.close) == (100.0, 110.0, 90.0, 90.0)
    assert bb.current is not None and bb.current.open == 105.0
