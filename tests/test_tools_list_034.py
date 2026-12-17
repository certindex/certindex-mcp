"""0.3.4 contract tests: tool docs, schema, annotations, request parity.

Pins the c.1 docstring byte for byte, the served description composition,
that every parameter is documented, that all eight tools carry annotations,
and that a call without the new options sends exactly the request 0.3.3 sent.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import httpx
import pytest
import respx

from certindex_mcp import server as srv
from certindex_mcp.client import CertIndexClient
from certindex_mcp.logged_at_semantics import CERT_ROW_LOGGED_AT_NOTE
from certindex_mcp.passive_data_semantics import MCP_PASSIVE_DATA_NOTE

BASE = "https://api.ctindex.io/mcp-api"
ROOT = Path(__file__).resolve().parents[1]

# Issue ennis1bj/CertIndex#2838, c.1, verbatim, one paragraph.
C1_DOCSTRING = (
    "List certificates for an exact domain name that are still valid and "
    "expire within the next `days` days, soonest first. Already-expired "
    "certificates are not returned. Use this for renewal checks on one host; "
    "use get_subdomains first to cover an apex, and get_domain_certificates "
    "for the full list regardless of expiry. `days` is 1-365 (default 30); "
    "out-of-range values are clamped and flagged with days_clamped. "
    "Precert/final-leaf twins are collapsed by default. On a domain "
    "CertIndex has not indexed yet the result is empty with a "
    "backfill_status sentinel: an empty list is not proof of no expiring "
    "certificates. Null key_type / is_weak_crypto means unknown."
)

TOOL_NAMES = {
    "search_certificates",
    "get_certificate",
    "get_domain_certificates",
    "get_subdomains",
    "get_latest_cert",
    "get_expiring_certs",
    "get_usage",
    "get_historical_backfill_status",
}

# (readOnlyHint, idempotentHint, openWorldHint); destructiveHint is False.
EXPECTED_ANNOTATIONS = {
    "search_certificates": (False, False, True),
    "get_certificate": (True, True, True),
    "get_domain_certificates": (False, False, True),
    "get_subdomains": (False, False, True),
    "get_latest_cert": (False, False, True),
    "get_expiring_certs": (False, False, True),
    "get_usage": (True, True, False),
    "get_historical_backfill_status": (True, True, True),
}

BANNED = [
    "real-time",
    "realtime",
    "guaranteed",
    "guarantee",
    "complete history",
    "full ct history",
    "full certificate-transparency history",
    "walked the full",
    "complete observation log",
    "exhaustive",
    "100%",
]


@pytest.fixture
def mcp(monkeypatch):
    monkeypatch.setenv("CERTINDEX_API_KEY", "k")
    return srv._build_server(CertIndexClient())


def _raw_docstring(name: str) -> str:
    tree = ast.parse((ROOT / "src/certindex_mcp/server.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            doc = ast.get_docstring(node, clean=False)
            assert doc is not None
            return doc
    raise AssertionError(f"{name} not found")


def test_get_expiring_certs_raw_docstring_is_c1_byte_for_byte():
    assert _raw_docstring("get_expiring_certs") == C1_DOCSTRING


@pytest.mark.asyncio
async def test_get_expiring_certs_served_description_composition(mcp):
    by_name = {t.name: t for t in await mcp.list_tools()}
    desc = by_name["get_expiring_certs"].description
    # passive-data note prefix + c.1, then the logged_at note that every
    # cert-row-returning tool carries.
    assert desc == f"{MCP_PASSIVE_DATA_NOTE}\n\n{C1_DOCSTRING}\n\n{CERT_ROW_LOGGED_AT_NOTE}"
    assert desc.startswith(f"{MCP_PASSIVE_DATA_NOTE}\n\n{C1_DOCSTRING}")


@pytest.mark.asyncio
async def test_exactly_eight_tools(mcp):
    assert {t.name for t in await mcp.list_tools()} == TOOL_NAMES


@pytest.mark.asyncio
async def test_every_parameter_has_a_description(mcp):
    for tool in await mcp.list_tools():
        for pname, prop in tool.input_schema.get("properties", {}).items():
            assert prop.get("description"), f"{tool.name}.{pname} undocumented"


@pytest.mark.asyncio
async def test_annotations_on_all_tools(mcp):
    for tool in await mcp.list_tools():
        ro, idem, ow = EXPECTED_ANNOTATIONS[tool.name]
        a = tool.annotations
        assert a is not None, tool.name
        assert a.title, tool.name
        assert (a.read_only_hint, a.idempotent_hint, a.open_world_hint) == (
            ro,
            idem,
            ow,
        ), tool.name
        assert a.destructive_hint is False, tool.name


@pytest.mark.asyncio
async def test_get_expiring_certs_schema(mcp):
    tool = {t.name: t for t in await mcp.list_tools()}["get_expiring_certs"]
    props = tool.input_schema["properties"]
    assert tool.input_schema["required"] == ["domain"]
    assert props["days"]["default"] == 30
    assert props["days"]["minimum"] == 1
    assert props["days"]["maximum"] == 365
    assert set(props) == {
        "domain",
        "days",
        "is_precert",
        "collapse_precert_twins",
        "wait_for_backfill",
    }
    assert props["collapse_precert_twins"]["default"] is True
    assert props["wait_for_backfill"]["default"] is True


@pytest.mark.asyncio
async def test_get_subdomains_documents_cursor_start_token(mcp):
    tool = {t.name: t for t in await mcp.list_tools()}["get_subdomains"]
    assert srv.CURSOR_START_TOKEN == "*"
    assert "'*'" in tool.input_schema["properties"]["cursor"]["description"]


@pytest.mark.asyncio
async def test_use_this_when_guidance(mcp):
    by_name = {t.name: t.description for t in await mcp.list_tools()}
    for name in (
        "get_domain_certificates",
        "get_latest_cert",
        "get_expiring_certs",
        "search_certificates",
    ):
        assert re.search(r"[Uu]se (this|[a-z_]+) ", by_name[name]), name
    assert "no certificates" in by_name["get_historical_backfill_status"]
    assert "Status only" in by_name["get_historical_backfill_status"]


@pytest.mark.asyncio
async def test_served_text_has_no_banned_phrases(mcp):
    blob = ""
    for tool in await mcp.list_tools():
        blob += f"{tool.name}\n{tool.description}\n{tool.input_schema}\n"
    low = blob.lower()
    for phrase in BANNED:
        assert phrase not in low, phrase


def test_readme_has_no_vendor_names_and_has_glama_badge():
    readme = (ROOT / "README.md").read_text()
    assert not re.search(r"postgres|neon|clickhouse|redis", readme, re.I)
    assert "glama.ai" in readme.lower()


# ---- request parity with 0.3.3 (default results must not change) ---------


async def _call(mcp, name, args, route):
    await mcp.call_tool(name, args)
    return route.calls.last.request


@pytest.mark.asyncio
@respx.mock
async def test_search_certificates_no_cursor_matches_0_3_3(mcp):
    route = respx.get(f"{BASE}/search_certificates").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    req = await _call(mcp, "search_certificates", {"domain": "example.com"}, route)
    assert req.url.path == "/mcp-api/search_certificates"
    assert dict(req.url.params) == {"domain": "example.com", "page": "1", "limit": "10"}
    req = await _call(mcp, "search_certificates", {}, route)
    assert dict(req.url.params) == {"page": "1", "limit": "10"}
    assert "cursor" not in req.url.params


@pytest.mark.asyncio
@respx.mock
async def test_get_domain_certificates_no_cursor_matches_0_3_3(mcp):
    route = respx.get(f"{BASE}/get_domain_certificates/example.com").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    req = await _call(mcp, "get_domain_certificates", {"domain": "example.com"}, route)
    assert req.url.path == "/mcp-api/get_domain_certificates/example.com"
    assert dict(req.url.params) == {
        "valid_only": "false",
        "include_enrichment": "false",
        "include_signals": "false",
        "page": "1",
        "limit": "10",
    }


@pytest.mark.asyncio
@respx.mock
async def test_cursor_is_forwarded_only_when_given(mcp):
    s = respx.get(f"{BASE}/search_certificates").mock(
        return_value=httpx.Response(200, json={})
    )
    d = respx.get(f"{BASE}/get_domain_certificates/example.com").mock(
        return_value=httpx.Response(200, json={})
    )
    req = await _call(mcp, "search_certificates", {"cursor": "abc"}, s)
    assert req.url.params["cursor"] == "abc"
    req = await _call(
        mcp, "get_domain_certificates", {"domain": "example.com", "cursor": "abc"}, d
    )
    assert req.url.params["cursor"] == "abc"


@pytest.mark.asyncio
@respx.mock
async def test_get_expiring_certs_defaults_match_0_3_3(mcp):
    route = respx.get(f"{BASE}/get_expiring_certs/example.com").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    req = await _call(mcp, "get_expiring_certs", {"domain": "example.com"}, route)
    assert req.url.path == "/mcp-api/get_expiring_certs/example.com"
    assert dict(req.url.params) == {"days": "30"}
    req = await _call(
        mcp, "get_expiring_certs", {"domain": "example.com", "days": 7}, route
    )
    assert dict(req.url.params) == {"days": "7"}


@pytest.mark.asyncio
@respx.mock
async def test_get_expiring_certs_forwards_new_options_when_set(mcp):
    route = respx.get(f"{BASE}/get_expiring_certs/example.com").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    req = await _call(
        mcp,
        "get_expiring_certs",
        {
            "domain": "example.com",
            "is_precert": False,
            "collapse_precert_twins": False,
            "wait_for_backfill": False,
        },
        route,
    )
    assert dict(req.url.params) == {
        "days": "30",
        "is_precert": "false",
        "collapse_precert_twins": "false",
        "wait_for_backfill": "false",
    }


@pytest.mark.asyncio
@respx.mock
async def test_out_of_range_days_is_forwarded_for_the_api_to_clamp(mcp):
    """The API clamps and sets days_clamped; the shim must not reject."""
    route = respx.get(f"{BASE}/get_expiring_certs/example.com").mock(
        return_value=httpx.Response(200, json={"days_clamped": True})
    )
    req = await _call(
        mcp, "get_expiring_certs", {"domain": "example.com", "days": 1000}, route
    )
    assert req.url.params["days"] == "1000"
