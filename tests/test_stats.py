"""통계적 엄밀함 검증 — PSR/DSR/MinTRL/PBO 의 성질."""
from __future__ import annotations

import pytest

from bot.stats import (
    deflated_sharpe_ratio,
    expected_max_sharpe,
    min_track_record_length,
    pbo_cscv,
    probabilistic_sharpe_ratio,
    sharpe_stats,
)


def test_sharpe_stats_basic_and_degenerate():
    s = sharpe_stats([0.01, 0.02, 0.03])
    assert s is not None and s.n == 3
    assert s.mean == pytest.approx(0.02)
    assert s.sharpe == pytest.approx(0.02 / s.std)
    assert s.skew == pytest.approx(0.0, abs=1e-9)      # 대칭 → 왜도 0
    assert sharpe_stats([0.01]) is None                # n<2
    assert sharpe_stats([0.01, 0.01, 0.01]) is None    # 분산 0


def test_psr_bounds_and_self_benchmark():
    r = [0.02, 0.01, 0.03, 0.015, 0.025]
    psr0 = probabilistic_sharpe_ratio(r, 0.0)
    assert 0.5 < psr0 <= 1.0                           # 양의 샤프 → >0.5
    own = sharpe_stats(r).sharpe
    assert probabilistic_sharpe_ratio(r, own) == pytest.approx(0.5, abs=1e-6)  # 벤치=자기샤프 → 0.5


def test_psr_increases_with_sample_size():
    small = [0.02, -0.01, 0.03] * 3     # 9 관측
    big = [0.02, -0.01, 0.03] * 20      # 60 관측, 동일 분포/샤프
    assert probabilistic_sharpe_ratio(big) > probabilistic_sharpe_ratio(small)


def test_expected_max_sharpe_monotonic():
    assert expected_max_sharpe(0.5, 1) == 0.0
    assert expected_max_sharpe(0.5, 100) > expected_max_sharpe(0.5, 10) > 0.0


def test_dsr_stricter_than_psr_and_decreasing_in_trials():
    r = [0.02, 0.01, 0.03, 0.015, 0.025, 0.01]
    psr = probabilistic_sharpe_ratio(r, 0.0)
    dsr10 = deflated_sharpe_ratio(r, 0.5, 10)
    dsr100 = deflated_sharpe_ratio(r, 0.5, 100)
    assert dsr10 <= psr                                # 디플레이션은 더 엄격
    assert dsr100 <= dsr10                             # 시행 많을수록 더 엄격


def test_min_track_record_length():
    r = [0.02, 0.01, 0.03, 0.015]
    assert min_track_record_length(r, 0.95) > 0
    assert min_track_record_length(r, 0.95, sr_benchmark=999) is None   # 샤프≤벤치 → 불가


def test_pbo_dominant_config_is_low():
    T, N = 48, 4
    matrix = []
    for t in range(T):
        row = [0.001 * (t % 3) - 0.001 for _ in range(N)]  # 나머지: 평균~0
        row[0] = 0.05 + 0.001 * (t % 2)                     # col0: 고평균·저분산 → 압도적
        matrix.append(row)
    pbo = pbo_cscv(matrix, n_splits=8)
    assert pbo is not None and pbo <= 0.25              # 우월 설정 → 과최적화 아님


def test_pbo_bad_shape_returns_none():
    assert pbo_cscv([[0.1, 0.2]], n_splits=8) is None   # T < n_splits
    assert pbo_cscv([], n_splits=8) is None
    assert pbo_cscv([[0.1, 0.2]] * 20, n_splits=7) is None  # 홀수 splits


def test_monte_carlo_block_bootstrap_deterministic():
    from bot.validate import monte_carlo
    args = [0.1, -0.05, 0.2, -0.1, 0.03, 0.04]
    a = monte_carlo(args, n_sims=200, seed=3, block=3)
    b = monte_carlo(args, n_sims=200, seed=3, block=3)
    assert a == b                                       # 같은 seed → 재현
    assert a is not None and 0.0 <= a.prob_profit <= 1.0
