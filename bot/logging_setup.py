"""로깅 설정 — text(사람용) 또는 json(구조적, 로그수집기용). run-id 로 실행을 구분한다.

무인 24h 운영에서 로그를 수집·검색하려면 구조적(JSON) 로깅이 편하다. `LOG_FORMAT=json` 이면
한 줄=한 JSON 이벤트로 찍혀 로키/클라우드로깅 등에서 필터링하기 쉽다. 기본은 text.
"""
from __future__ import annotations

import json
import logging
import sys


class JsonFormatter(logging.Formatter):
    """한 줄 = 한 JSON 이벤트. run_id 를 모든 이벤트에 부착."""

    def __init__(self, run_id: str = "") -> None:
        super().__init__()
        self._run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if self._run_id:
            payload["run_id"] = self._run_id
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(fmt: str = "text", level: int = logging.INFO, run_id: str = "") -> None:
    """루트 로거를 (재)설정. fmt='json' 이면 구조적, 그 외 text."""
    handler = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        handler.setFormatter(JsonFormatter(run_id))
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s", datefmt="%H:%M:%S")
        )
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
