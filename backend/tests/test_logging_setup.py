import logging
from pathlib import Path

from app.logging_setup import configure_logging


def test_httpx_request_urls_are_not_logged_at_info_level(
    tmp_path: Path,
) -> None:
    root_logger = logging.getLogger()
    httpx_logger = logging.getLogger("httpx")
    old_handlers = root_logger.handlers[:]
    old_root_level = root_logger.level
    old_httpx_level = httpx_logger.level
    try:
        configure_logging(tmp_path / "jarvis.log", "INFO")
        assert httpx_logger.getEffectiveLevel() >= logging.WARNING
    finally:
        for handler in root_logger.handlers:
            if handler not in old_handlers:
                handler.close()
        root_logger.handlers[:] = old_handlers
        root_logger.setLevel(old_root_level)
        httpx_logger.setLevel(old_httpx_level)
