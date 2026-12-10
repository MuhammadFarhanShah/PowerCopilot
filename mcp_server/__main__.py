"""Entrypoint for running the MCP server over stdio."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp_server.server import (
    PROFILE_IN_APP,
    PROFILE_STANDALONE,
    CORE_TOOLS,
    create_server,
)


def _dump_schemas() -> None:
    """Write docs/mcp_schemas.json for both tool profiles and exit."""

    async def _collect(profile: str) -> list[dict]:
        server = create_server(profile=profile)
        tools = await server.list_tools()
        return [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.input_schema,
                "tier": "core" if t.name in CORE_TOOLS else "extended",
            }
            for t in tools
        ]

    async def _both_profiles() -> dict[str, list[dict]]:
        return {
            PROFILE_IN_APP: await _collect(PROFILE_IN_APP),
            PROFILE_STANDALONE: await _collect(PROFILE_STANDALONE),
        }

    schemas = asyncio.run(_both_profiles())
    out_path = Path(__file__).resolve().parent.parent / "docs" / "mcp_schemas.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(schemas, indent=2), encoding="utf-8")
    sys.exit(0)


def main() -> None:
    if "--dump-schemas" in sys.argv:
        _dump_schemas()
    server = create_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
