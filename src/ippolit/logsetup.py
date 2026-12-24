"""Logging set up so the systemd journal sees the right priority.

Everything a container writes to stderr lands in the journal as an *error*, so routine
messages must not go there: INFO and WARNING go to stdout, ERROR and above (and uncaught
tracebacks, which Python always writes to stderr) go to stderr. `journalctl -p err` then
shows only real problems.
"""

import copy
import logging
import sys
from typing import Any


class BelowError(logging.Filter):
    """Lets through only records below ERROR (for the stdout handler)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno < logging.ERROR


def setup(level: int | str, fmt: str) -> None:
    """Configure the root logger: INFO/WARNING to stdout, ERROR and up to stderr."""
    formatter = logging.Formatter(fmt)
    out = logging.StreamHandler(sys.stdout)
    out.addFilter(BelowError())
    out.setFormatter(formatter)
    err = logging.StreamHandler(sys.stderr)
    err.setLevel(logging.ERROR)
    err.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [out, err]
    root.setLevel(level)


def uvicorn_log_config() -> dict[str, Any]:
    """uvicorn's default logging config, with the same stdout/stderr split.

    uvicorn sends its general messages ("connection open", startup) to stderr by default;
    its access log already goes to stdout and stays as it is.
    """
    import uvicorn.config

    config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    config.setdefault("filters", {})["below_error"] = {"()": "ippolit.logsetup.BelowError"}
    config["handlers"]["default"] = {
        "formatter": "default",
        "class": "logging.StreamHandler",
        "stream": "ext://sys.stdout",
        "filters": ["below_error"],
    }
    config["handlers"]["default_error"] = {
        "formatter": "default",
        "class": "logging.StreamHandler",
        "stream": "ext://sys.stderr",
        "level": "ERROR",
    }
    config["loggers"]["uvicorn"]["handlers"] = ["default", "default_error"]
    return config
