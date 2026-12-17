"""MCP SDK v2 stdio entry point for certindex-mcp.

Eight tools that mirror the hosted CertIndex MCP surface
(``https://api.ctindex.io/mcp``). Each tool:

  1. Validates input client-side (rejects malformed hostnames /
     SHA-256s / overlong substrings before going to the wire).
  2. Forwards to ``GET /mcp-api/<tool>`` on the configured base URL.
  3. Returns the upstream JSON body verbatim, or a structured error
     dict on validation failure / HTTP error.

The entry point :func:`main` runs the server over stdio so any MCP
client (Claude Desktop, Continue, MCP Inspector, …) can spawn it.

NB: this module deliberately does NOT use ``from __future__ import
annotations``. Preserve runtime annotations for tool-schema introspection;
the stdio tests verify schemas and calls at the client-visible boundary.

Cursor pagination
-----------------
Three tools support cursor pagination: ``search_certificates``,
``get_domain_certificates`` and ``get_subdomains``. The start-of-enumeration
value is ``cursor="*"`` (:data:`CURSOR_START_TOKEN`). Some MCP host runtimes
coalesce an empty string argument to ``None`` before it reaches the handler,
silently downgrading cursor mode to offset page 1; ``"*"`` is a single
non-empty character that cannot be coalesced away and cannot be confused with
a continuation cursor. ``cursor=""`` is still accepted as a legacy start. With
no ``cursor`` argument the request is exactly the offset-mode request earlier
releases sent.
"""

import asyncio
import logging
from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__
from .client import CertIndexClient
from .logged_at_semantics import CERT_ROW_LOGGED_AT_NOTE
from .passive_data_semantics import MCP_PASSIVE_DATA_NOTE
from .validation import (
    McpValidationError,
    clamp_limit,
    clamp_page,
    validate_domain,
    validate_san,
    validate_sha256_hex,
    validate_substring,
)

logger = logging.getLogger("certindex_mcp")

# Coalescing-proof start-of-enumeration token (mirrors the server-side
# constant in the hosted API). Prefer this over the empty string when starting
# a keyset enumeration: some MCP host runtimes coalesce ``cursor=""`` to
# ``None`` before it reaches the server, silently switching to offset mode.
# ``"*"`` is non-empty and non-base64, so it is never confused with a
# continuation cursor.
CURSOR_START_TOKEN = "*"

CERT_TOOLS_RETURNING_ROWS = frozenset(
    {
        "search_certificates",
        "get_certificate",
        "get_domain_certificates",
        "get_latest_cert",
        "get_expiring_certs",
    }
)

# Title and behaviour hints, matching the hosted CertIndex MCP server.
# Domain-scoped lookups are not read-only: a lookup of a domain that is not
# indexed yet starts internal indexing and the lookup is kept for 30 days, so
# a later call can return different data. They reach outside CertIndex for a
# DNS existence check, hence ``openWorldHint``.
TOOL_ANNOTATIONS: dict[str, ToolAnnotations] = {
    "search_certificates": ToolAnnotations(
        title="Search Certificates",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
    "get_certificate": ToolAnnotations(
        title="Get Certificate",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
    "get_domain_certificates": ToolAnnotations(
        title="Get Domain Certificates",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
    "get_subdomains": ToolAnnotations(
        title="Get Subdomains",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
    "get_latest_cert": ToolAnnotations(
        title="Get Latest Certificate",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
    "get_expiring_certs": ToolAnnotations(
        title="Get Expiring Certificates",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
    "get_usage": ToolAnnotations(
        title="Get Usage",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
    "get_historical_backfill_status": ToolAnnotations(
        title="Get Historical Backfill Status",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
}


def _cert_row_doc(base: str) -> str:
    """Append the shared logged_at semantics block to a cert-returning tool."""
    return f"{base.rstrip()}\n\n{CERT_ROW_LOGGED_AT_NOTE}"


def _prepend_passive_data_note(fn):
    """GH #2199: prepend passive-CT semantics before the SDK reads the docstring."""
    doc = fn.__doc__ or ""
    if "sends no traffic to the queried domain's hosts" not in doc:
        fn.__doc__ = f"{MCP_PASSIVE_DATA_NOTE}\n\n{doc.lstrip()}"
    return fn


def _domain_param(description: str = 'Exact domain name (e.g. "example.com").'):
    return Annotated[str, Field(description=description)]


_INCLUDE_ENRICHMENT = (
    "When true, attach registration, DNS and network-owner context for "
    "{subject} under '{key}'."
)
_INCLUDE_SIGNALS = (
    "When true, also attach derived attribution signals under '{key}' "
    "(issuer_diversity_score, wildcard_breadth, third_party_vendors, "
    "weak_crypto_reasons). Implies enrichment. Requires a paid CertIndex "
    "plan (Pro or higher); free-tier keys get a tier_not_entitled error."
)
_PAGE = "Page number (1-indexed). Ignored in cursor mode."


def _build_server(client: CertIndexClient):
    """Construct and return a configured SDK v2 MCPServer.

    Factored out of :func:`main` so unit tests can inject a stubbed
    :class:`CertIndexClient` (e.g. one backed by :mod:`respx`).
    """
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer("certindex", version=__version__)

    def tool(fn):
        """Register a tool with the title and hints from TOOL_ANNOTATIONS."""
        ann = TOOL_ANNOTATIONS[fn.__name__]
        return mcp.tool(title=ann.title, annotations=ann)(fn)

    def cert_tool(fn):
        """Register an MCP tool whose response includes certificate rows."""
        fn.__doc__ = _cert_row_doc(fn.__doc__ or "")
        return tool(fn)

    @cert_tool
    @_prepend_passive_data_note
    async def search_certificates(
        domain: Annotated[
            str | None,
            Field(
                description=(
                    "Exact domain or subdomain to scope the search "
                    '(e.g. "api.example.com"). Omit for an unscoped search; '
                    "unscoped cn / issuer / san searches may be refused."
                )
            ),
        ] = None,
        cn: Annotated[
            str | None,
            Field(
                description=(
                    "Subject CN, case-insensitive substring "
                    '(e.g. "example"). Use together with domain.'
                )
            ),
        ] = None,
        issuer: Annotated[
            str | None,
            Field(
                description=(
                    "Issuer name, case-insensitive substring matched against "
                    "the issuer CN and organization."
                )
            ),
        ] = None,
        san: Annotated[
            str | None,
            Field(
                description=(
                    "Exact SAN value present on the certificate (a leading "
                    '"*." wildcard is kept). Use together with domain.'
                )
            ),
        ] = None,
        expired: Annotated[
            bool | None,
            Field(
                description=(
                    "true = expired certificates only; false = currently "
                    "valid only; omit = both."
                )
            ),
        ] = None,
        is_wildcard: Annotated[
            bool | None,
            Field(
                description=(
                    "true = wildcard certificates only; false = non-wildcard "
                    "only; omit = both."
                )
            ),
        ] = None,
        page: Annotated[int, Field(description=_PAGE)] = 1,
        limit: Annotated[
            int,
            Field(
                description=(
                    "Results per page. Offset mode clamps this to 1-50; in "
                    "cursor mode the server applies your plan's ceiling."
                )
            ),
        ] = 10,
        cursor: Annotated[
            str | None,
            Field(
                description=(
                    f"Keyset cursor. Pass '{CURSOR_START_TOKEN}' to start an "
                    "enumeration, then each response's next_cursor until it "
                    "is null. Omit for offset pagination. An empty string "
                    "also starts an enumeration but some host runtimes drop "
                    "it, so prefer '*'."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Search the CT certificate index by domain, CN, issuer, SAN,
        validity, or wildcard status.

        Use this when you need to filter by CN, issuer, SAN, validity or
        wildcard status. Use get_domain_certificates to list every
        certificate for one exact domain, get_certificate when you already
        have a SHA-256, and get_latest_cert for the current certificate.

        Two pagination modes:

        * **Offset (default):** ``page``/``limit`` (limit clamped to 50),
          ordered by first_seen DESC.
        * **Cursor:** pass ``cursor="*"`` (the coalescing-proof start token)
          or ``cursor=""`` (empty string) to start a keyset enumeration
          ordered by first_seen DESC with a monotone id tie-break (stable
          against concurrent inserts; ``limit`` may go up to your tier
          ceiling). Then pass each response's ``next_cursor`` back until
          the response carries ``next_cursor: null`` — that marks the
          terminal page. ``page`` is ignored in cursor mode.

        Returns a ``has_more`` boolean for paging (no unbounded COUNT)."""
        try:
            params = {
                "domain": validate_domain(domain) if domain else None,
                "cn": validate_substring(cn, parameter="cn"),
                "issuer": validate_substring(issuer, parameter="issuer"),
                "san": validate_san(san),
                "expired": expired,
                "is_wildcard": is_wildcard,
                "page": clamp_page(page),
            }
            if cursor is not None:
                # Cursor mode: the server enforces the tier-aware limit
                # ceiling itself (up to 1000); don't pre-clamp to the
                # offset-mode maximum here. ``cursor="*"`` (preferred) or
                # ``cursor=""`` must survive to the wire; the client only
                # drops None-valued params.
                if not isinstance(limit, int) or isinstance(limit, bool):
                    return McpValidationError("limit", "must be an integer").to_tool_error()
                params["limit"] = max(1, limit)
                params["cursor"] = cursor
            else:
                params["limit"] = clamp_limit(limit)
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get("/search_certificates", params=params)

    @cert_tool
    @_prepend_passive_data_note
    async def get_certificate(
        sha256: Annotated[
            str,
            Field(description="64-character hex SHA-256 certificate fingerprint."),
        ],
        include_enrichment: Annotated[
            bool,
            Field(
                description=_INCLUDE_ENRICHMENT.format(
                    subject="the certificate's primary hostname", key="enrichment"
                )
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Fetch a single cert by its 64-char hex SHA-256 fingerprint.

        Set ``include_enrichment=true`` to attach RDAP + DNS + ASN/hosting
        context for the cert's primary hostname under ``enrichment``."""
        try:
            sha = validate_sha256_hex(sha256)
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get(
            f"/get_certificate/{sha}",
            params={"include_enrichment": include_enrichment},
        )

    @cert_tool
    @_prepend_passive_data_note
    async def get_domain_certificates(
        domain: _domain_param(),
        valid_only: Annotated[
            bool,
            Field(description="When true, return only certificates that have not expired."),
        ] = False,
        include_enrichment: Annotated[
            bool,
            Field(
                description=_INCLUDE_ENRICHMENT.format(
                    subject="the domain", key="enrichment"
                )
            ),
        ] = False,
        include_signals: Annotated[
            bool,
            Field(description=_INCLUDE_SIGNALS.format(key="enrichment.signals")),
        ] = False,
        page: Annotated[int, Field(description=_PAGE)] = 1,
        limit: Annotated[
            int,
            Field(
                description=(
                    "Results per page. Offset mode clamps this to 1-50; in "
                    "cursor mode the server applies your plan's ceiling."
                )
            ),
        ] = 10,
        cursor: Annotated[
            str | None,
            Field(
                description=(
                    f"Keyset cursor. Pass '{CURSOR_START_TOKEN}' to start an "
                    "enumeration, then each response's next_cursor until it "
                    "is null. Omit for offset pagination. An empty string "
                    "also starts an enumeration but some host runtimes drop "
                    "it, so prefer '*'."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """List certificates for an exact domain name. Cold domains
        return a ``backfill_status`` sentinel; retry per the hint.

        Use this when you want every certificate for one exact domain,
        including expired ones. Use get_expiring_certs for renewal checks,
        get_latest_cert for the current certificate, get_subdomains to
        enumerate the names under an apex, and search_certificates to
        filter by issuer, CN or SAN.

        Set ``include_enrichment=true`` to attach RDAP + DNS + ASN/hosting
        context for the domain under ``enrichment``.

        Set ``include_signals=true`` to also attach derived attribution
        signals under ``enrichment.signals`` (issuer_diversity_score,
        wildcard_breadth, third_party_vendors, weak_crypto_reasons).
        Implies enrichment. Requires a paid CertIndex plan (Pro or
        higher); free-tier keys get a ``tier_not_entitled`` error.

        Two pagination modes:

        * **Offset (deprecated):** ``page``/``limit`` (limit clamped to 50).
          Offset-mode responses carry a ``Deprecation: true`` header — migrate
          to cursor mode.
        * **Cursor:** pass ``cursor="*"`` (the coalescing-proof start token)
          or ``cursor=""`` (empty string) to start a keyset enumeration
          ordered by cert id DESC (stable against concurrent inserts; ``limit``
          may go up to your tier ceiling). Then pass each response's
          ``next_cursor`` back until ``next_cursor: null`` marks the terminal
          page. ``page`` is ignored in cursor mode."""
        try:
            d = validate_domain(domain)
            params = {
                "valid_only": valid_only,
                "include_enrichment": include_enrichment,
                "include_signals": include_signals,
            }
            if cursor is not None:
                # Cursor mode: the server enforces the tier-aware limit
                # ceiling itself (up to 1000); don't pre-clamp to the
                # offset-mode maximum here. ``cursor="*"`` (preferred) or
                # ``cursor=""`` must survive to the wire.
                if not isinstance(limit, int) or isinstance(limit, bool):
                    return McpValidationError("limit", "must be an integer").to_tool_error()
                params["limit"] = max(1, limit)
                params["cursor"] = cursor
            else:
                params["page"] = clamp_page(page)
                params["limit"] = clamp_limit(limit)
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get(f"/get_domain_certificates/{d}", params=params)

    @tool
    @_prepend_passive_data_note
    async def get_subdomains(
        domain: _domain_param('Root domain to query (e.g. "example.com").'),
        page: Annotated[int, Field(description=_PAGE)] = 1,
        limit: Annotated[
            int,
            Field(
                description=(
                    "Results per page. Offset mode clamps this to 1-50 (default "
                    "25); in cursor mode the server applies your plan's ceiling."
                )
            ),
        ] = 25,
        cursor: Annotated[
            str | None,
            Field(
                description=(
                    f"Keyset cursor. Pass '{CURSOR_START_TOKEN}' to start an "
                    "enumeration in subdomain-name order, then each response's "
                    "next_cursor until it is null. Omit for offset pagination "
                    "(popularity order). An empty string also starts an "
                    "enumeration but some host runtimes drop it, so prefer '*'."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Enumerate unique subdomains seen in CT logs.

        Two pagination modes:

        * **Offset (default):** ``page``/``limit`` (limit clamped to 50),
          ordered by popularity (cert_count DESC).
        * **Cursor:** pass ``cursor="*"`` (the coalescing-proof start token,
          preferred) or ``cursor=""`` (empty string) to start a keyset
          enumeration ordered by subdomain name ASC (stable against
          concurrent inserts; ``limit`` may go up to your tier ceiling).
          Then pass each response's ``next_cursor`` back until the
          response carries ``next_cursor: null`` — that marks the terminal
          page. ``page`` is ignored in cursor mode.

        Use ``cursor="*"`` rather than ``cursor=""`` when connecting through
        a host runtime or HTTP intermediary that may coalesce an empty string
        to null: ``"*"`` is non-empty and cannot be dropped.
        """
        try:
            d = validate_domain(domain)
            params: dict[str, Any] = {"page": clamp_page(page)}
            if cursor is not None:
                # Cursor mode: the server enforces the tier-aware limit
                # ceiling itself (up to 1000); don't pre-clamp to the
                # offset-mode maximum here. ``cursor="*"`` (preferred) or
                # ``cursor=""`` must survive to the wire (client only drops
                # None-valued params).
                if not isinstance(limit, int) or isinstance(limit, bool):
                    return McpValidationError("limit", "must be an integer").to_tool_error()
                params["limit"] = max(1, limit)
                params["cursor"] = cursor
            else:
                params["limit"] = clamp_limit(limit)
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get(f"/get_subdomains/{d}", params=params)

    @cert_tool
    @_prepend_passive_data_note
    async def get_latest_cert(
        domain: _domain_param(),
        include_enrichment: Annotated[
            bool,
            Field(
                description=_INCLUDE_ENRICHMENT.format(
                    subject="the domain", key="cert.enrichment"
                )
            ),
        ] = False,
        include_signals: Annotated[
            bool,
            Field(description=_INCLUDE_SIGNALS.format(key="cert.enrichment.signals")),
        ] = False,
        include_precerts: Annotated[
            bool,
            Field(
                description=(
                    "When false (default), a final (leaf) certificate always "
                    "beats any precertificate; a precert is returned only when "
                    "the index holds no final cert for the domain. When true, "
                    "precerts compete on equal terms (newest issuance wins)."
                )
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Most recent CURRENTLY-VALID cert for a domain (or
        ``{cert: null}`` with a backfill sentinel on cold domains).

        Use this when you need the certificate a domain is serving now. Use
        get_domain_certificates for the full list including expired
        certificates, and get_expiring_certs to find certificates about to
        expire.

        Currently-valid certificates are always preferred. By default
        (``include_precerts=false``) a final (leaf) certificate always
        beats ANY precertificate — a precert is only returned when the
        index holds no final cert for the domain at all. Set
        ``include_precerts=true`` to let precerts compete on equal terms
        (newest issuance wins even if only its precert has been
        observed). Only when the index holds NO currently-valid
        certificate is an expired one returned — then the response
        carries a top-level ``warning`` field. Never treat a response
        with ``warning`` set as the domain's active cert.

        Set ``include_enrichment=true`` to attach RDAP + DNS + ASN/hosting
        context for the domain under ``cert.enrichment``.

        Set ``include_signals=true`` to also attach derived attribution
        signals under ``cert.enrichment.signals`` (issuer_diversity_score,
        wildcard_breadth, third_party_vendors, weak_crypto_reasons).
        Implies enrichment. Requires a paid CertIndex plan (Pro or
        higher); free-tier keys get a ``tier_not_entitled`` error."""
        try:
            d = validate_domain(domain)
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get(
            f"/get_latest_cert/{d}",
            params={
                "include_enrichment": include_enrichment,
                "include_signals": include_signals,
                "include_precerts": include_precerts,
            },
        )

    @cert_tool
    @_prepend_passive_data_note
    async def get_expiring_certs(
        domain: _domain_param(),
        days: Annotated[
            int,
            Field(
                # Advertise the range in the schema without enforcing it in
                # the SDK: the hosted API clamps out-of-range values and
                # flags them (days_clamped / days_requested), so the value is
                # forwarded as given.
                json_schema_extra={"minimum": 1, "maximum": 365},
                description=(
                    "Lookahead window in days (1-365, default 30). "
                    "Out-of-range values are clamped and flagged with "
                    "days_clamped."
                ),
            ),
        ] = 30,
        is_precert: Annotated[
            bool | None,
            Field(
                description=(
                    "true = precertificates only; false = final leaf "
                    "certificates only; omit = both."
                )
            ),
        ] = None,
        collapse_precert_twins: Annotated[
            bool,
            Field(
                description=(
                    "Collapse precert/final-leaf twin pairs to the final leaf "
                    "(default true) so a certificate is not counted twice. "
                    "Set false for the raw one-row-per-entry listing."
                )
            ),
        ] = True,
        wait_for_backfill: Annotated[
            bool,
            Field(
                description=(
                    "When false, a domain that is not indexed yet returns a "
                    "'not_indexed' sentinel immediately and CertIndex does "
                    "not start internal indexing for it. Defaults to true."
                )
            ),
        ] = True,
    ) -> dict[str, Any]:
        """List certificates for an exact domain name that are still valid and expire within the next `days` days, soonest first. Already-expired certificates are not returned. Use this for renewal checks on one host; use get_subdomains first to cover an apex, and get_domain_certificates for the full list regardless of expiry. `days` is 1-365 (default 30); out-of-range values are clamped and flagged with days_clamped. Precert/final-leaf twins are collapsed by default. On a domain CertIndex has not indexed yet the result is empty with a backfill_status sentinel: an empty list is not proof of no expiring certificates. Null key_type / is_weak_crypto means unknown."""  # noqa: E501
        try:
            d = validate_domain(domain)
            if not isinstance(days, int) or isinstance(days, bool):
                raise McpValidationError("days", "must be an integer")
            params: dict[str, Any] = {"days": days}
            # Forward the new options only when they differ from the server
            # defaults, so a default call sends the same request as before.
            if is_precert is not None:
                params["is_precert"] = is_precert
            if collapse_precert_twins is not True:
                params["collapse_precert_twins"] = collapse_precert_twins
            if wait_for_backfill is not True:
                params["wait_for_backfill"] = wait_for_backfill
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get(f"/get_expiring_certs/{d}", params=params)

    @tool
    async def get_usage() -> dict[str, Any]:
        """Return the caller's tier, current usage, remaining quota,
        billing period boundary, and add-on entitlements — lets an agent
        budget its own calls. Not rate-limited."""
        return await client.get("/usage")

    @tool
    async def get_historical_backfill_status(
        domain: _domain_param(),
    ) -> dict[str, Any]:
        """Report the status of the paid deep-historical certificate
        backfill for a domain. Status only: it returns no certificates,
        only entitlement, an estimate and progress.

        Active-cert lookups are always free and instant via the other
        tools; this covers the SEPARATE paid per-domain add-on for
        historical (expired-certificate) backfill. Coverage is limited to
        the CT logs CertIndex has ingested and is reported as complete,
        partial, in-progress, or lower-bound. An un-entitled caller gets ``entitled:
        false`` and a hint; an entitled caller receives a wall-clock
        estimate plus live progress."""
        try:
            d = validate_domain(domain)
        except McpValidationError as exc:
            return exc.to_tool_error()
        return await client.get("/historical_backfill_status", params={"domain": d})

    return mcp


def main() -> None:
    """CLI entry point — runs the MCP server over stdio."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    client = CertIndexClient()
    server = _build_server(client)
    asyncio.run(server.run_stdio_async())


if __name__ == "__main__":
    main()
