"""Process configuration, from the environment set by the trusted launcher (FR-1, NFR-4)."""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

ENV_STAFF_ID = "EA_STAFF_ID"
ENV_DB_PATH = "EA_DB_PATH"
ENV_LOG_FILE = "EA_LOG_FILE"
ENV_LOG_LEVEL = "EA_LOG_LEVEL"


def default_db_path() -> Path:
    return Path(os.environ.get(ENV_DB_PATH) or Path.cwd() / "data" / "assistance.db")


@dataclass(frozen=True)
class Config:
    db_path: Path
    staff_id: str | None  # the caller identity for this whole server process
    log_file: str | None
    log_level: str

    @classmethod
    def from_env(cls) -> Config:
        staff_id = (os.environ.get(ENV_STAFF_ID) or "").strip() or None
        return cls(
            db_path=default_db_path(),
            staff_id=staff_id,
            log_file=os.environ.get(ENV_LOG_FILE) or None,
            log_level=(os.environ.get(ENV_LOG_LEVEL) or "INFO").upper(),
        )


def configure_logging(config: Config) -> None:
    """Application logs go to stderr or a file, never stdout: stdout is the MCP channel."""
    handler: logging.Handler = (
        logging.FileHandler(config.log_file, encoding="utf-8") if config.log_file else logging.StreamHandler(sys.stderr)
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(config.log_level)
