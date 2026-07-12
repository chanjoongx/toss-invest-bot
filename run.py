"""엔트리포인트.

사용법:
  python run.py            # 봇 실행 (.env 의 DRY_RUN 따름)
  python run.py accounts   # 계좌 목록 조회 (accountSeq 확인용)
  python run.py discover   # 주요 응답 원형 출력 (필드명 확인용)
  python run.py notify     # 알림(슬랙/디스코드/텔레그램) + 하트비트 동작 테스트
  python run.py backtest SYMBOL [interval] [count]   # 전략 백테스트 (예: backtest 005930 1m 500)
  python run.py optimize SYMBOL [interval] [count]   # train/test 파라미터 탐색 (과최적화 점검)
  python run.py walkforward SYMBOL [interval] [count] # 워크포워드 OOS + 몬테카를로 강건성
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import sys
import uuid

from bot.backtest import fetch_bars, format_report, simulate
from bot.client import TossClient
from bot.config import Config
from bot.engine import Engine
from bot.logging_setup import setup_logging
from bot.notify import Notifier
from bot.optimize import format_opt, format_rigor, grid_search, rigor_stats
from bot.strategy import build_strategy, build_strategy_params
from bot.validate import format_monte_carlo, format_walk_forward, monte_carlo, walk_forward

log = logging.getLogger("run")


async def _accounts(cfg: Config) -> None:
    async with TossClient(cfg) as c:
        print(await c.get_accounts())


async def _discover(cfg: Config) -> None:
    sym = cfg.watch_symbols[0] if cfg.watch_symbols else "005930"
    async with TossClient(cfg) as c:
        print("── /api/v1/prices ──")
        print(await c.get_prices([sym]))
        print("── /api/v1/holdings ──")
        print(await c.get_holdings())
        print("── /api/v1/buying-power ──")
        print(await c.get_buying_power())


async def _notify(cfg: Config) -> None:
    n = Notifier(cfg)
    print(f"백엔드: {n.backend}  (heartbeat={'ON' if cfg.heartbeat_url else 'OFF'})")
    try:
        await n.send("토스 봇 알림 테스트 — 이 메시지가 보이면 정상입니다.", "info")
        await n.send("경고 레벨 테스트", "warn")
        await n.heartbeat_ping()
        print("전송 완료. 채널을 확인하세요. (console 백엔드면 위 로그로 출력됨)")
    finally:
        await n.aclose()


async def _backtest(cfg: Config) -> None:
    if len(sys.argv) < 3:
        print("사용법: python run.py backtest SYMBOL [interval=1m] [count=500]")
        return
    symbol = sys.argv[2]
    interval = sys.argv[3] if len(sys.argv) > 3 else "1m"
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 500
    params = build_strategy_params()
    async with TossClient(cfg) as c:
        bars = await fetch_bars(c, symbol, interval, count)
    if len(bars) < params.window + params.atr_period + 5:
        print(f"봉이 부족합니다({len(bars)}개). count 를 늘리거나 다른 종목을 시도하세요.")
        return
    rep = simulate(bars, build_strategy(params), symbol=symbol, lot=params.lot, interval=interval,
                   slippage_bps=cfg.backtest_slippage_bps)
    print(format_report(symbol, params.name, len(bars), rep))


async def _optimize(cfg: Config) -> None:
    if len(sys.argv) < 3:
        print("사용법: python run.py optimize SYMBOL [interval=1m] [count=1000]")
        return
    symbol = sys.argv[2]
    interval = sys.argv[3] if len(sys.argv) > 3 else "1m"
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 1000
    base = build_strategy_params()
    grid = ({"entry_z": [1.0, 1.5, 2.0], "tp_k": [1.0, 1.5, 2.0, 2.5], "sl_k": [0.8, 1.0, 1.5]}
            if base.name == "reversion"
            else {"tp_k": [1.0, 1.5, 2.0, 2.5], "sl_k": [0.8, 1.0, 1.5], "trail_k": [1.0, 1.5, 2.0]})
    async with TossClient(cfg) as c:
        bars = await fetch_bars(c, symbol, interval, count)
    if len(bars) < 2 * (base.window + base.atr_period + 5):
        print(f"봉이 부족합니다({len(bars)}개). train/test 분할엔 더 많은 count 가 필요합니다.")
        return
    workers = os.cpu_count() if len(bars) >= 6000 else None   # 큰 히스토리에서만 병렬(작으면 오버헤드)
    results = grid_search(bars, grid, base=base, symbol=symbol, interval=interval,
                          slippage_bps=cfg.backtest_slippage_bps, workers=workers)
    print(format_opt(results, list(grid)))
    best = results[0]
    print(f"\n최적(train Sharpe {best.score:.2f}) → test 구간 검증:")
    print(format_report(symbol, base.name, len(bars), best.test))
    rig = rigor_stats(results, bars, symbol=symbol, interval=interval,
                      slippage_bps=cfg.backtest_slippage_bps, workers=workers)
    if rig:
        print()
        print(format_rigor(rig))


async def _walkforward(cfg: Config) -> None:
    if len(sys.argv) < 3:
        print("사용법: python run.py walkforward SYMBOL [interval=1m] [count=3000]")
        return
    symbol = sys.argv[2]
    interval = sys.argv[3] if len(sys.argv) > 3 else "1m"
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 3000
    base = build_strategy_params()
    grid = ({"entry_z": [1.0, 1.5, 2.0], "tp_k": [1.0, 1.5, 2.0], "sl_k": [0.8, 1.0, 1.5]}
            if base.name == "reversion"
            else {"tp_k": [1.0, 1.5, 2.0], "sl_k": [0.8, 1.0, 1.5], "trail_k": [1.0, 1.5, 2.0]})
    async with TossClient(cfg) as c:
        bars = await fetch_bars(c, symbol, interval, count)
    workers = os.cpu_count() if len(bars) >= 6000 else None
    wf = walk_forward(bars, grid, base=base, symbol=symbol, interval=interval,
                      slippage_bps=cfg.backtest_slippage_bps, workers=workers, embargo=base.window)
    if wf is None:
        print("봉이 부족합니다. count 를 늘리세요.")
        return
    print(format_walk_forward(symbol, wf))
    full = simulate(bars, build_strategy(base), symbol=symbol, interval=interval,
                    slippage_bps=cfg.backtest_slippage_bps)
    trades = [t.ret for t in full.trades]
    mc = monte_carlo(trades, n_sims=1000, seed=0, block=5)   # 블록 부트스트랩(자기상관 보존)
    print()
    if mc:
        print(format_monte_carlo(mc))
        if len(trades) < 30:
            print(f"  ⚠ 트레이드 {len(trades)}개 — 30개 미만이면 통계적으로 신뢰 어려움")
    else:
        print("(트레이드가 없어 몬테카를로 생략)")


async def _run(cfg: Config) -> None:
    engine = Engine(cfg)
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        # Windows 일부 시그널 미지원 → KeyboardInterrupt 로 처리
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(s, engine.stop)
    try:
        await engine.run()
    finally:
        await engine.aclose()


def main() -> None:
    cfg = Config()
    setup_logging(cfg.log_format, run_id=uuid.uuid4().hex[:8])
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    coro = {"accounts": _accounts, "discover": _discover, "notify": _notify,
            "backtest": _backtest, "optimize": _optimize,
            "walkforward": _walkforward, "run": _run}.get(cmd)
    if coro is None:
        print(__doc__)
        sys.exit(1)
    if cmd != "notify":  # notify 테스트는 API 자격증명 불필요
        cfg.validate()
    try:
        asyncio.run(coro(cfg))
    except KeyboardInterrupt:
        log.info("종료(사용자 중단)")


if __name__ == "__main__":
    main()
