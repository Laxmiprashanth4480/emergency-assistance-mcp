"""Write the live tool contract (names, descriptions, input/output schemas, annotations)
discovered over MCP to docs/tool-schemas.json.

    python scripts/dump_schemas.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client

from emergency_assistance.reset_db import reset_database

ROOT = Path(__file__).resolve().parents[1]


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "schema.db"
        reset_database(db)
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "emergency_assistance"],
            env={"EA_DB_PATH": str(db), "EA_STAFF_ID": "cb_case_worker", "EA_LOG_LEVEL": "WARNING"},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
    out = ROOT / "docs" / "tool-schemas.json"
    out.write_text(
        json.dumps([t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools], indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(tools)} tool definitions to {out}")


if __name__ == "__main__":
    asyncio.run(main())
