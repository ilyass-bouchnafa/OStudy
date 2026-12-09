"""
src/logging_setup.py

Logs of the server: one line per event, each with the id of the request that
caused it, as text (reading in a terminal) or JSON (one object per line, for
Docker and a log collector). Without this configuration, Python only prints
warnings: the INFO lines of the modules were lost.
"""

import json
import logging
import re
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Optional

# Id of the request being served; "-" outside a request (sync in the background, startup)
request_id: ContextVar[str] = ContextVar("request_id", default="-")

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# Libraries that log every HTTP call or every model load at INFO
_QUIET = ("httpx", "httpx2", "httpcore", "urllib3", "googleapiclient.discovery_cache", "sentence_transformers", "filelock",
          "huggingface_hub", "multipart")
_HANDLER_NAME = "ostudy"


def new_request_id(given: Optional[str] = None) -> str:
    """The caller's X-Request-ID when it is a plain short id, else a new one."""
    if given and _VALID_ID.match(given):
        return given
    return uuid.uuid4().hex[:12]


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line; the fields given with extra={...} are kept."""

    _STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "request_id"}

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        entry.update({k: v for k, v in vars(record).items() if k not in self._STANDARD and not k.startswith("_")})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


TEXT_FORMAT = "%(asctime)s %(levelname)-7s [%(request_id)s] %(name)s: %(message)s"


def configure(level: str = "INFO", fmt: str = "text") -> None:
    """Sets the root logger once (calling it again replaces its own handler, nothing else)."""
    root = logging.getLogger()
    for handler in [h for h in root.handlers if h.get_name() == _HANDLER_NAME]:
        root.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.set_name(_HANDLER_NAME)
    handler.addFilter(_RequestIdFilter())
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(TEXT_FORMAT))
    root.addHandler(handler)
    root.setLevel(level)
    for name in _QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    # One line per request is written by the server itself, with its id and duration
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
