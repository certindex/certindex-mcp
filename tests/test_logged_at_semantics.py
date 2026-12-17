"""logged_at semantics on cert-returning OSS MCP tools (#513)."""
from __future__ import annotations

import ast
import pathlib

import pytest

from certindex_mcp import server as oss_server
from certindex_mcp.logged_at_semantics import (
    CERT_ROW_LOGGED_AT_NOTE,
    LOGGED_AT_FIELD_PHRASES,
)


def _rest_models_source() -> str:
    models = (
        pathlib.Path(__file__).resolve().parents[3]
        / "certindex"
        / "api"
        / "models.py"
    )
    if not models.is_file():
        # The standalone package repo has no monorepo next to it; the
        # monorepo mirror (oss/certindex-mcp) does, and runs this check.
        pytest.skip("monorepo REST models not available in the standalone repo")
    return models.read_text()


def test_shared_phrases_present_in_rest_and_oss_note():
    rest = _rest_models_source()
    for phrase in LOGGED_AT_FIELD_PHRASES:
        assert phrase in rest, f"REST models.py missing {phrase!r}"
        assert phrase in CERT_ROW_LOGGED_AT_NOTE, f"OSS note missing {phrase!r}"


def test_cert_row_doc_helper_appends_semantics():
    doc = oss_server._cert_row_doc("Example cert tool.")
    assert doc.startswith("Example cert tool.")
    for phrase in LOGGED_AT_FIELD_PHRASES:
        assert phrase in doc


def test_cert_returning_tools_use_cert_tool_decorator():
    """Each cert-returning tool is registered through ``@cert_tool``.

    Checked on the AST, not on source text: tools stack other decorators
    (``@_prepend_passive_data_note``) between ``@cert_tool`` and the
    ``def``. ``@cert_tool`` must be the OUTERMOST decorator, because it
    registers the function it receives; anything above it would wrap a
    function FastMCP never sees.
    """
    tree = ast.parse(pathlib.Path(oss_server.__file__).read_text())
    defs = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
    }
    for name in oss_server.CERT_TOOLS_RETURNING_ROWS:
        assert name in defs, f"{name} is listed but not defined in server.py"
        decorators = defs[name].decorator_list
        assert decorators, f"{name} has no decorators"
        outer = decorators[0]
        assert isinstance(outer, ast.Name) and outer.id == "cert_tool", (
            f"{name} must use @cert_tool as its outermost decorator so "
            "logged_at guidance is in tools/list"
        )


async def test_cert_tools_list_logged_at_guidance(monkeypatch):
    """tools/list descriptions of cert-returning tools carry the note."""
    monkeypatch.setenv("CERTINDEX_API_KEY", "test-key")
    from certindex_mcp.client import CertIndexClient

    mcp = oss_server._build_server(CertIndexClient())
    by_name = {t.name: t.description or "" for t in await mcp.list_tools()}
    assert set(by_name) >= oss_server.CERT_TOOLS_RETURNING_ROWS
    for name in oss_server.CERT_TOOLS_RETURNING_ROWS:
        for phrase in LOGGED_AT_FIELD_PHRASES:
            assert phrase in by_name[name], f"{name} missing {phrase!r}"
