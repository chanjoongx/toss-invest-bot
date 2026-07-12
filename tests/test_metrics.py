"""성과지표 검증 — 손계산 가능한 값으로."""
from __future__ import annotations

import math

import pytest

from bot import metrics


def test_max_drawdown_value_and_duration():
    mdd, dur = metrics.max_drawdown([1.0, 1.2, 0.9, 1.1])  # 고점 1.2 → 0.9 = -25%
    assert mdd == pytest.approx(-0.25)
    assert dur == 2  # 0.9, 1.1 두 봉 동안 고점 미회복


def test_max_drawdown_monotonic_up_is_zero():
    mdd, dur = metrics.max_drawdown([1.0, 1.1, 1.2, 1.3])
    assert mdd == 0.0 and dur == 0


def test_sharpe_known():
    # 평균 0.02, 표본표준편차 0.01, ppy=1 → 2.0
    assert metrics.sharpe([0.02, 0.01, 0.03], ppy=1) == pytest.approx(2.0)


def test_sharpe_zero_variance():
    assert metrics.sharpe([0.01, 0.01, 0.01], ppy=252) == 0.0


def test_sortino_no_downside_is_zero():
    assert metrics.sortino([0.01, 0.02, 0.03], ppy=1) == 0.0


def test_sortino_positive_with_downside():
    val = metrics.sortino([0.02, -0.01, 0.03], ppy=1)
    assert val > 0 and math.isfinite(val)


def test_cagr_doubles():
    # 한 해(ppy=len)만에 2배 → CAGR ≈ 100%
    assert metrics.cagr([1.0, 1.5, 2.0], ppy=3) == pytest.approx(1.0)


def test_cagr_wipeout():
    assert metrics.cagr([1.0, 0.5, 0.0], ppy=3) == -1.0


def test_summarize_trade_stats():
    stats = metrics.summarize(
        trade_returns=[0.1, 0.2, -0.1],
        equity_curve=[1.0, 1.1, 1.32, 1.188],
        ppy=252,
    )
    assert stats.n_trades == 3
    assert stats.win_rate == pytest.approx(2 / 3)
    assert stats.profit_factor == pytest.approx(3.0)   # 0.3 이익 / 0.1 손실
    assert stats.expectancy == pytest.approx(0.0667, abs=1e-3)
    assert stats.best == 0.2 and stats.worst == pytest.approx(-0.1)


def test_summarize_profit_factor_infinite_when_no_losses():
    stats = metrics.summarize(trade_returns=[0.1, 0.2], equity_curve=[1.0, 1.1, 1.32], ppy=252)
    assert math.isinf(stats.profit_factor)


def test_format_stats_runs():
    stats = metrics.summarize(trade_returns=[0.1, -0.05], equity_curve=[1.0, 1.1, 1.045], ppy=252)
    out = metrics.format_stats("테스트", stats)
    assert "Sharpe" in out and "MDD" in out
