"""로깅 설정 검증 — JSON 포매터 + setup_logging 무해성."""
from __future__ import annotations

import json
import logging

from bot.logging_setup import JsonFormatter, setup_logging


def test_json_formatter_emits_valid_json():
    rec = logging.LogRecord("bot.x", logging.INFO, "f.py", 1, "체결 %s주", (3,), None)
    data = json.loads(JsonFormatter("abc123").format(rec))
    assert data["level"] == "INFO"
    assert data["logger"] == "bot.x"
    assert data["msg"] == "체결 3주"
    assert data["run_id"] == "abc123"


def test_json_formatter_omits_empty_run_id():
    rec = logging.LogRecord("bot.x", logging.WARNING, "f.py", 1, "warn", (), None)
    assert "run_id" not in json.loads(JsonFormatter().format(rec))


def test_setup_logging_variants_do_not_crash():
    root = logging.getLogger()
    saved = root.handlers[:]
    try:
        setup_logging("json", run_id="r1")
        logging.getLogger("bot.t").info("hi")
        setup_logging("text")
        logging.getLogger("bot.t").info("bye")
        assert len(root.handlers) == 1
    finally:
        root.handlers[:] = saved
