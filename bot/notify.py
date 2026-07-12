"""알림 + 외부 dead-man's-switch 하트비트.

지원 백엔드(설정된 것 자동 선택, 우선순위 slack > discord > telegram > console):
  - Slack   : Incoming Webhook URL 하나만 있으면 됨 (가장 간단)
  - Discord : Webhook URL (슬랙과 동일 방식, 본문 키만 'content')
  - Telegram: 봇 토큰 + chat_id
  - console : 아무것도 설정 안 하면 로그로만 출력

알림 전송 실패는 절대 봇을 죽이지 않습니다(모두 try/except). 같은 메시지 폭주를 막기 위해
dedup_key + dedup_sec 로 디바운스합니다.
"""
from __future__ import annotations

import logging
import time

import httpx

from .config import Config

log = logging.getLogger("bot.notify")

_LEVELS = {"info": 0, "warn": 1, "error": 2, "critical": 3}
_EMOJI = {"info": "🟢", "warn": "🟡", "error": "🔴", "critical": "🚨"}


class Notifier:
    def __init__(self, cfg: Config):
        self._cfg = cfg
        self._http = httpx.AsyncClient(timeout=10.0)
        self._min = _LEVELS.get(cfg.notify_min_level.lower(), 0)
        self._last: dict[str, float] = {}

        if cfg.slack_webhook_url:
            self.backend = "slack"
        elif cfg.discord_webhook_url:
            self.backend = "discord"
        elif cfg.telegram_bot_token and cfg.telegram_chat_id:
            self.backend = "telegram"
        else:
            self.backend = "console"
        log.info("알림 백엔드: %s%s", self.backend,
                 " (+heartbeat)" if cfg.heartbeat_url else "")

    async def aclose(self) -> None:
        await self._http.aclose()

    async def send(self, text: str, level: str = "info", *,
                   dedup_key: str | None = None, dedup_sec: float = 60.0) -> None:
        if _LEVELS.get(level, 0) < self._min:
            return
        if dedup_key is not None:
            now = time.monotonic()
            if now - self._last.get(dedup_key, 0.0) < dedup_sec:
                return
            self._last[dedup_key] = now

        msg = f"{_EMOJI.get(level, '')} {text}".strip()
        try:
            if self.backend == "slack":
                await self._http.post(self._cfg.slack_webhook_url, json={"text": msg})
            elif self.backend == "discord":
                await self._http.post(self._cfg.discord_webhook_url, json={"content": msg})
            elif self.backend == "telegram":
                await self._http.post(
                    f"https://api.telegram.org/bot{self._cfg.telegram_bot_token}/sendMessage",
                    json={"chat_id": self._cfg.telegram_chat_id, "text": msg},
                )
            else:
                log.info("[NOTIFY:%s] %s", level, text)
        except Exception:  # 알림 실패가 봇을 죽이면 안 됨
            log.warning("알림 전송 실패(무시): %s", text)

    async def heartbeat_ping(self) -> None:
        """외부 dead-man's-switch(healthchecks.io 등)로 핑. 핑이 멈추면 외부에서 알림."""
        if not self._cfg.heartbeat_url:
            return
        try:
            await self._http.get(self._cfg.heartbeat_url)
        except Exception:
            log.debug("heartbeat ping 실패(무시)")
