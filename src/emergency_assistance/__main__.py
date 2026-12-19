"""Normal server startup over stdio:  python -m emergency_assistance

Reads configuration from the environment set by the trusted launcher:
  EA_STAFF_ID   fixture staff identity this process acts as (required for any tool call)
  EA_DB_PATH    SQLite path (default ./data/assistance.db)
  EA_LOG_FILE   optional log file (default: stderr). stdout is reserved for MCP messages.
Startup never seeds or migrates; run `python -m emergency_assistance.reset_db` first.
"""

from __future__ import annotations

import logging
import sys

from .config import ENV_STAFF_ID, Config, configure_logging
from .db import DatabaseNotInitialized, assert_initialized
from .server import build_server
from .service import AssistanceService


def main() -> int:
    config = Config.from_env()
    configure_logging(config)
    log = logging.getLogger("emergency_assistance")
    try:
        assert_initialized(config.db_path)
    except DatabaseNotInitialized as exc:
        log.error("%s", exc)
        return 2
    if config.staff_id is None:
        # Start anyway so clients get a structured UNAUTHENTICATED error rather than a dead process.
        log.warning("%s is not set: every tool call will be rejected as UNAUTHENTICATED.", ENV_STAFF_ID)
    log.info("Starting emergency-assistance MCP server (stdio) db=%s staff=%s", config.db_path, config.staff_id)
    server = build_server(AssistanceService(config.db_path), identity=lambda: config.staff_id)
    server.run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
