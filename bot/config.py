"""환경변수 기반 설정 + 공용 유틸(KST 시각)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

KST = ZoneInfo("Asia/Seoul")


def now_kst() -> datetime:
    """현재 시각(KST). 시장 시간/레이트리밋 피크 판정에 사용."""
    return datetime.now(KST)


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "y", "on")


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _symbols(name: str) -> list[str]:
    raw = os.getenv(name, "")
    return [s.strip() for s in raw.split(",") if s.strip()]


@dataclass(frozen=True)
class Config:
    client_id: str = field(default_factory=lambda: os.getenv("TOSS_CLIENT_ID", ""))
    client_secret: str = field(default_factory=lambda: os.getenv("TOSS_CLIENT_SECRET", ""))
    account_seq: str = field(default_factory=lambda: os.getenv("TOSS_ACCOUNT_SEQ", ""))
    base_url: str = field(default_factory=lambda: os.getenv("TOSS_BASE_URL", "https://openapi.tossinvest.com"))

    dry_run: bool = field(default_factory=lambda: _bool("DRY_RUN", True))
    watch_symbols: list[str] = field(default_factory=lambda: _symbols("WATCH_SYMBOLS"))

    # WAF/엣지 부하(약관상 '비정상 부하' 신호) 방지로 기본 폴링을 보수적으로. 1분봉 능동매매엔 충분.
    tick_interval_sec: float = field(default_factory=lambda: float(_int("TICK_INTERVAL_SEC", 5)))
    order_poll_interval_sec: float = field(default_factory=lambda: float(_int("ORDER_POLL_INTERVAL_SEC", 3)))

    # 리스크 한도 (1회 주문 명목금액은 통화별로 분리: KR=KRW, US=USD)
    max_orders_per_day: int = field(default_factory=lambda: _int("MAX_ORDERS_PER_DAY", 200))
    max_notional_per_order: int = field(default_factory=lambda: _int("MAX_NOTIONAL_PER_ORDER", 100_000))
    max_notional_usd: int = field(default_factory=lambda: _int("MAX_NOTIONAL_USD", 200))
    per_symbol_cooldown_sec: float = field(default_factory=lambda: float(_int("PER_SYMBOL_COOLDOWN_SEC", 5)))
    max_shares_per_symbol: int = field(default_factory=lambda: _int("MAX_SHARES_PER_SYMBOL", 10))

    # 일일 실현손실 정지 (0=비활성, 통화별). 손실이 이 값 이상이면 신규 진입만 중단(청산은 계속).
    max_daily_loss_krw: int = field(default_factory=lambda: _int("MAX_DAILY_LOSS_KRW", 0))
    max_daily_loss_usd: int = field(default_factory=lambda: _int("MAX_DAILY_LOSS_USD", 0))
    # 포지션 사이징: fixed(STRATEGY_LOT 고정) | risk(ATR 손절폭 기준 1회 위험예산으로 수량 산정)
    position_sizing: str = field(default_factory=lambda: os.getenv("POSITION_SIZING", "fixed"))
    risk_per_trade_krw: int = field(default_factory=lambda: _int("RISK_PER_TRADE_KRW", 0))
    risk_per_trade_usd: int = field(default_factory=lambda: _int("RISK_PER_TRADE_USD", 0))

    # 장 운영시간 게이팅 — 허용 세션(쉼표): regularMarket / preMarket / afterMarket / dayMarket
    kr_sessions: list[str] = field(default_factory=lambda: _symbols("KR_SESSIONS") or ["regularMarket"])
    us_sessions: list[str] = field(default_factory=lambda: _symbols("US_SESSIONS") or ["regularMarket"])
    pretrade_checks: bool = field(default_factory=lambda: _bool("PRETRADE_CHECKS", True))
    # 시간외(프리/애프터/데이마켓)에선 시장가가 거부될 수 있어 지정가로 전환. 호가단위 자동 반올림.
    extended_use_limit: bool = field(default_factory=lambda: _bool("EXTENDED_USE_LIMIT", True))
    limit_slip_ticks: int = field(default_factory=lambda: _int("LIMIT_SLIP_TICKS", 0))
    # 장 마감 전 자동청산 (기본 off): 현재 세션 종료 N분 전 보유분을 시장가로 정리(밤샘 갭 위험 회피)
    eod_flatten: bool = field(default_factory=lambda: _bool("EOD_FLATTEN", False))
    eod_flatten_minutes: float = field(default_factory=lambda: _float("EOD_FLATTEN_MINUTES", 5.0))

    # 알림 (셋 중 설정된 것 자동 선택: slack > discord > telegram > console)
    slack_webhook_url: str = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL", ""))
    discord_webhook_url: str = field(default_factory=lambda: os.getenv("DISCORD_WEBHOOK_URL", ""))
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", ""))
    notify_min_level: str = field(default_factory=lambda: os.getenv("NOTIFY_MIN_LEVEL", "info"))
    # 외부 dead-man's-switch (healthchecks.io 등) 핑 URL. 핑이 끊기면 외부 서비스가 알림.
    heartbeat_url: str = field(default_factory=lambda: os.getenv("HEARTBEAT_URL", ""))
    heartbeat_interval_sec: float = field(default_factory=lambda: float(_int("HEARTBEAT_INTERVAL_SEC", 300)))

    # 백테스트 현실화(슬리피지 bps) — 라이브엔 영향 없음
    backtest_slippage_bps: float = field(default_factory=lambda: _float("BACKTEST_SLIPPAGE_BPS", 0.0))
    # 로깅 포맷 (text|json)
    log_format: str = field(default_factory=lambda: os.getenv("LOG_FORMAT", "text"))

    # HTTP
    request_timeout_sec: float = 10.0
    max_retries: int = 3

    def validate(self) -> None:
        missing = [k for k in ("client_id", "client_secret") if not getattr(self, k)]
        if missing:
            raise SystemExit(
                f"필수 환경변수 누락: {', '.join('TOSS_' + m.upper() for m in missing)}. "
                ".env 를 채우세요 (.env.example 참고)."
            )


def is_kr_symbol(symbol: str) -> bool:
    """국내 종목 = 6자리 숫자. 그 외는 미국 티커로 간주."""
    return symbol.isdigit() and len(symbol) == 6
