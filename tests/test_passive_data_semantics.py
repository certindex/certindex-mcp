"""Passive-CT tool description contract (GH #2199)."""
from __future__ import annotations

import pathlib
import sys

_ROOT = pathlib.Path(__file__).resolve().parents[1] / "src"
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from certindex_mcp import server as oss_server  # noqa: E402
from certindex_mcp.passive_data_semantics import (  # noqa: E402
    MCP_PASSIVE_DATA_NOTE,
    MCP_PASSIVE_DATA_TOOL_NAMES,
)


async def test_passive_tools_expose_note_in_tools_list(monkeypatch):
    """tools/list descriptions of the passive tools carry the note."""
    monkeypatch.setenv("CERTINDEX_API_KEY", "k")
    from certindex_mcp.client import CertIndexClient

    mcp = oss_server._build_server(CertIndexClient())
    by_name = {t.name: t for t in await mcp.list_tools()}
    for name in MCP_PASSIVE_DATA_TOOL_NAMES:
        desc = by_name[name].description or ""
        assert MCP_PASSIVE_DATA_NOTE in desc, name
        assert desc.startswith(MCP_PASSIVE_DATA_NOTE), name
