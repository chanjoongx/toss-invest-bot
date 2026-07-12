"""통계적 엄밀함 — 선택편향·과최적화를 정직하게 다루는 도구 (Bailey & López de Prado).

퀀트 백테스트의 최대 함정: '많이 시도해서 고른 최고값'은 고른 행위 자체로 부풀려진다.
이 모듈은 그걸 정량화한다:
  - **PSR**(확률적 샤프): 표본 크기·왜도·첨도를 반영해 '진짜 샤프 > 기준'일 확률.
  - **DSR**(디플레이티드 샤프): 시행횟수 N 으로 벤치마크를 부풀려 선택편향을 제거한 PSR.
  - **MinTRL**: 샤프가 통계적으로 유의하려면 필요한 최소 관측 수.
  - **PBO**(과최적화 확률, CSCV): in-sample 최고 설정이 out-of-sample 에서 중앙값 미만일 확률.

여기서 Sharpe 는 전부 **관측단위(비연율)** — mean/std. (PSR/DSR 공식은 비연율 샤프를 쓴다.)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations
from statistics import NormalDist

_N = NormalDist()
_EULER = 0.5772156649015329


@dataclass
class SharpeStats:
    n: int
    mean: float
    std: float
    sharpe: float      # 비연율 샤프 = mean/std
    skew: float
    kurt: float        # 비초과 첨도(정규분포 = 3)


def sharpe_stats(returns: list[float]) -> SharpeStats | None:
    """수익률 시퀀스 → 관측단위 샤프 + 왜도/첨도. 관측 2개 미만·분산 0 이면 None."""
    n = len(returns)
    if n < 2:
        return None
    mean = sum(returns) / n
    m2 = sum((r - mean) ** 2 for r in returns) / n
    if m2 <= 0:
        return None
    m3 = sum((r - mean) ** 3 for r in returns) / n
    m4 = sum((r - mean) ** 4 for r in returns) / n
    return SharpeStats(n=n, mean=mean, std=math.sqrt(m2), sharpe=mean / math.sqrt(m2),
                       skew=m3 / m2 ** 1.5, kurt=m4 / m2 ** 2)


def probabilistic_sharpe_ratio(returns: list[float], sr_benchmark: float = 0.0) -> float | None:
    """PSR — '진짜 샤프 > sr_benchmark' 확률(0~1). 표본·왜도·첨도 반영."""
    s = sharpe_stats(returns)
    if s is None:
        return None
    denom = math.sqrt(max(1e-12, 1 - s.skew * s.sharpe + (s.kurt - 1) / 4 * s.sharpe ** 2))
    return _N.cdf((s.sharpe - sr_benchmark) * math.sqrt(s.n - 1) / denom)


def expected_max_sharpe(sharpe_variance: float, n_trials: int) -> float:
    """N 개 독립 시행에서 귀무(진짜 엣지 0) 하 기대되는 최대 샤프 = 선택편향의 크기."""
    if n_trials < 2 or sharpe_variance <= 0:
        return 0.0
    a = _N.inv_cdf(1 - 1.0 / n_trials)
    b = _N.inv_cdf(1 - 1.0 / (n_trials * math.e))
    return math.sqrt(sharpe_variance) * ((1 - _EULER) * a + _EULER * b)


def deflated_sharpe_ratio(returns: list[float], sharpe_variance: float, n_trials: int) -> float | None:
    """DSR — 시행횟수로 부풀린 벤치마크 대비 PSR. 선택편향 제거. ≥0.95 여야 '진짜 엣지'로 신뢰."""
    return probabilistic_sharpe_ratio(returns, sr_benchmark=expected_max_sharpe(sharpe_variance, n_trials))


def min_track_record_length(returns: list[float], target_prob: float = 0.95,
                            sr_benchmark: float = 0.0) -> float | None:
    """MinTRL — PSR 이 target_prob 이상 되려면 필요한 최소 관측 수. 샤프≤벤치마크면 None."""
    s = sharpe_stats(returns)
    if s is None or s.sharpe <= sr_benchmark:
        return None
    z = _N.inv_cdf(target_prob)
    var_term = 1 - s.skew * s.sharpe + (s.kurt - 1) / 4 * s.sharpe ** 2
    return 1 + var_term * (z / (s.sharpe - sr_benchmark)) ** 2


def _sharpe_only(col: list[float]) -> float:
    n = len(col)
    if n < 2:
        return 0.0
    m = sum(col) / n
    v = sum((x - m) ** 2 for x in col) / n
    return m / math.sqrt(v) if v > 0 else 0.0


def pbo_cscv(perf_matrix: list[list[float]], n_splits: int = 10) -> float | None:
    """PBO(과최적화 확률) — CSCV. perf_matrix[t][j] = 시점 t 에서 설정 j 의 수익.

    시간축을 n_splits(짝수) 조각으로 나눠 절반을 IS·절반을 OOS 로 하는 모든 조합에서,
    IS 최고 설정이 OOS 에서 중앙값 미만인 비율. 0.5 근처면 백테스트가 사실상 노이즈 선택.
    """
    t = len(perf_matrix)
    if n_splits < 2 or n_splits % 2 != 0 or t < n_splits:
        return None
    n_cfg = len(perf_matrix[0]) if perf_matrix else 0
    if n_cfg < 2:
        return None
    bounds = [round(i * t / n_splits) for i in range(n_splits + 1)]
    blocks = [list(range(bounds[i], bounds[i + 1])) for i in range(n_splits)]
    half = n_splits // 2
    overfit = total = 0
    for is_idx in combinations(range(n_splits), half):
        is_set = set(is_idx)
        is_rows = [r for b in is_idx for r in blocks[b]]
        oos_rows = [r for b in range(n_splits) if b not in is_set for r in blocks[b]]
        is_sr = [_sharpe_only([perf_matrix[i][j] for i in is_rows]) for j in range(n_cfg)]
        oos_sr = [_sharpe_only([perf_matrix[i][j] for i in oos_rows]) for j in range(n_cfg)]
        best = max(range(n_cfg), key=lambda j: is_sr[j])
        rank = sum(1 for j in range(n_cfg) if oos_sr[j] <= oos_sr[best])   # OOS 상대순위(1~N)
        omega = rank / (n_cfg + 1)
        lam = math.log(omega / (1 - omega)) if 0 < omega < 1 else (1e9 if omega >= 1 else -1e9)
        overfit += lam <= 0        # OOS 중앙값 미만 = 과최적화
        total += 1
    return overfit / total if total else None
