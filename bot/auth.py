"""OAuth2 Client Credentials 토큰 매니저 — 만료 전 자동 재발급."""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from .config import Config

log = logging.getLogger("bot.auth")


class AuthManager:
    def __init__(self, http: httpx.AsyncClient, cfg: Config, limiter):
        self._http = http
        self._cfg = cfg
        self._limiter = limiter
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def token(self) -> str:
        # 만료 60초 전이면 갱신
        if self._token and time.monotonic() < self._expires_at - 60:
            return self._token
        async with self._lock:
            if self._token and time.monotonic() < self._expires_at - 60:
                return self._token
            await self._issue()
            return self._token  # type: ignore[return-value]

    def invalidate(self) -> None:
        """401 등으로 강제 재발급이 필요할 때."""
        self._token = None
        self._expires_at = 0.0

    async def _issue(self) -> None:
        await self._limiter.acquire()
        resp = await self._http.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self._cfg.client_id,
                "client_secret": self._cfg.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        expires_in = float(body.get("expires_in", 3600))
        self._expires_at = time.monotonic() + expires_in
        log.info("access token 발급 완료 (expires_in=%.0fs)", expires_in)
