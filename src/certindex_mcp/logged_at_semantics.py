"""Shared ``logged_at`` field semantics for OSS MCP tool descriptions.

Mirrors ``CertificateSummary.logged_at`` in ``certindex/api/models.py`` so
REST, hosted MCP, and the published ``certindex-mcp`` package cannot drift.
"""

# Required substrings asserted by certindex/tests/test_timestamp_contract.py
# against both this module and api/models.py.
LOGGED_AT_FIELD_PHRASES: tuple[str, ...] = (
    "NOT when CertIndex ingested it",
    "CT-log timestamp is unavailable",
    "does not mean the certificate was observed at",
    "never synthesized into",
)

# Appended to every tool docstring that returns certificate rows.
CERT_ROW_LOGGED_AT_NOTE = (
    "Certificate rows include ``logged_at`` (CT-log leaf timestamp, RFC 6962 "
    "§3.4 — when the log committed the entry, NOT when CertIndex ingested it) "
    "and ``first_seen`` (CertIndex database write time). ``logged_at`` is null "
    "for pre-migration-0065 RFC 6962 rows and any path that could not supply the "
    "value. A null ``logged_at`` means the CT-log timestamp is unavailable for "
    "that row; it does not mean the certificate was observed at ``first_seen``, "
    "and ``first_seen`` is never synthesized into ``logged_at``. Do not "
    "compute detection latency as ``now − logged_at`` when ``logged_at`` is "
    "null or coalesce it to ``first_seen``."
)
