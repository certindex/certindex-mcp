"""Shared passive-CT semantics for OSS MCP tool descriptions (GH #2199).

Mirrors ``certindex/api/mcp_passive_data.py`` so hosted MCP and the published
``certindex-mcp`` package cannot drift.
"""

MCP_PASSIVE_DATA_NOTE: str = (
    "Reads public Certificate Transparency log data from CertIndex's index. "
    "Passive: sends no traffic to the queried domain's hosts, though CertIndex "
    "may make standard DNS lookups for the domain. No domain ownership is "
    "required."
)

MCP_PASSIVE_DATA_PHRASES: tuple[str, ...] = (
    "Reads public Certificate Transparency log data",
    "sends no traffic to the queried domain's hosts",
    "No domain ownership is required",
)

MCP_PASSIVE_DATA_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "search_certificates",
        "get_certificate",
        "get_domain_certificates",
        "get_subdomains",
        "get_latest_cert",
        "get_expiring_certs",
    }
)

SUBDOMAIN_DISCOVERY_PURPOSE: str = (
    "inventory of publicly logged hostnames for asset discovery, monitoring, "
    "and research"
)

MCP_SERVER_PASSIVE_INSTRUCTION: str = (
    "CT queries read public Certificate Transparency log data from CertIndex's "
    "index only; they are passive (send no traffic to the queried domain's "
    "hosts, though CertIndex may make standard DNS lookups for the domain) and "
    "do not require domain ownership."
)