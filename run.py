"""엔트리포인트.

사용법:
  python run.py            # 봇 실행 (.env 의 DRY_RUN 따름)
  python run.py accounts   # 계좌 목록 조회 (accountSeq 확인용)
  python run.py discover   # 주요 응답 원형 출력 (필드명 확인용)
  python run.py notify     # 알림(슬랙/디스코드/텔레그램) + 하트비트 동작 테스트
  python run.py backtest SYMBOL [interval] [count]   # 전략 백테스트 (예: backtest 005930 1m 500)
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys

from bot.backtest import fetch_bars, format_report, simulate
from bot.client import TossClient
from bot.config import Config
from bot.engine import Engine
from bot.notify import Notifier
from bot.strategy import build_strategy, build_strategy_params

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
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
    rep = simulate(bars, build_strategy(params), symbol=symbol, lot=params.lot)
    print(format_report(symbol, params.name, len(bars), rep))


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
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    coro = {"accounts": _accounts, "discover": _discover, "notify": _notify,
            "backtest": _backtest, "run": _run}.get(cmd)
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
