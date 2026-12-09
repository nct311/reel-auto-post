"""Log xoay vòng (10 MB/file) và tự che bí mật trước khi ghi (NFR-01)."""
from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler

from .config import LOG_DIR

_SECRET_PATTERNS = [
    re.compile(r"((?:access[_-]token|fb_exchange_token|input_token|client_secret)=)[^&\s\"']+", re.I),
    re.compile(r"(\"?(?:token|access[_-]token|client_secret|password|cookie)\"?\s*[:=]\s*\"?)[^\"',\s}]+", re.I),
    re.compile(r"\bEAA[A-Za-z0-9]{20,}"),  # dạng token Page của Meta
]


def mask_secrets(text: str) -> str:
    for pat in _SECRET_PATTERNS:
        if pat.groups:
            text = pat.sub(lambda m: m.group(1) + "***", text)
        else:
            text = pat.sub("***", text)
    return text


class _MaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_secrets(record.getMessage())
        record.args = ()
        return True


def setup_logging() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("rap")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=10 * 1024 * 1024,
                             backupCount=19, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.addFilter(_MaskFilter())
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.addFilter(_MaskFilter())
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


log = setup_logging()
