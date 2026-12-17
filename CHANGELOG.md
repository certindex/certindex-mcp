# Changelog

## 0.3.4 (unreleased)

- Add an optional `cursor` argument to `search_certificates` and
  `get_domain_certificates` (keyset paging; omit it for the first page, then
  pass each response's `next_cursor`). Calls without `cursor` send the same
  request as 0.3.3.
- Add the passive-data note to the lookup tools and the `logged_at` note to
  the tools that return certificate rows, matching the hosted CertIndex MCP
  server.
- `get_expiring_certs`: new description (valid-only, soonest first, `days`
  1-365 with out-of-range values clamped and flagged with `days_clamped`,
  empty result is not proof of no expiring certificates); new optional
  `is_precert`, `collapse_precert_twins` and `wait_for_backfill` arguments,
  sent only when set.
- Add tool annotations (title, read-only, idempotent, destructive, open-world
  hints) to all eight tools, and a description to every parameter.
- Add "use this when / use X instead" guidance to `search_certificates`,
  `get_domain_certificates`, `get_latest_cert` and `get_expiring_certs`.
- `get_historical_backfill_status` is described as status only: it returns no
  certificates.
- `get_subdomains`: document `*` as the cursor start token.
- README: remove a database vendor name, add a Glama score badge section and
  refresh the tool table.
- Not yet published: do not release before the hosted empty-list fix is served.

## 0.3.3 (2026-12-08)

- Reword the `get_historical_backfill_status` tool description: the paid
  add-on is a historical (expired-certificate) backfill whose coverage is
  limited to the CT logs CertIndex has ingested and is reported as
  complete, partial, in-progress, or lower-bound. This matches the hosted
  CertIndex MCP server. No tool, argument, configuration or dependency
  changes.

## 0.3.2 (2026-12-04)

- Remove the `submit_global_sweep` and `get_sweep_results` tools. Every
  selector they accepted (domain-less `cn`, `issuer`, `san_contains`) has been
  refused upstream since the global substring indexes were dropped, so they
  could not return results. The REST routes they wrapped, `POST /v1/sweeps`
  and `GET /v1/sweeps/{job_id}`, now return HTTP 410 with
  `error: "sweeps_removed"`. Use `search_certificates` with `domain=` for
  scoped queries and keyword watchlists for brand monitoring.
- The package now exposes eight tools, matching the hosted CertIndex MCP
  server. No argument, configuration or dependency changes to the remaining
  tools.

## 0.3.1 (2026-12-02)

- Add one-click install badges (VS Code via the MCP Registry, Cursor with
  the remote URL) and a hosted MCP setup table (Claude, ChatGPT, Claude
  Code, VS Code, Cursor, other Streamable HTTP clients) to the README. Every
  ctindex.io link carries `utm_source` for signup attribution.
- `server.json`: keep the 0.3.0 registry title, icon and
  `CERTINDEX_BASE_URL` entry and move to the `2025-12-11` schema. The
  Streamable HTTP remote now treats `X-API-Key` as optional, because the
  hosted server supports OAuth 2.1 sign-in (RFC 9728 discovery, PKCE S256,
  Client ID Metadata Documents or dynamic registration). The OAuth discovery
  endpoints are listed under publisher-provided `_meta`.
- Point `websiteUrl` at the `/docs/mcp` setup guide with registry attribution.
- No tool, argument or dependency changes from 0.3.0.

## 0.3.0 (2026-11)

- Replace the README's unsourced corpus-size and growth figures with scoped
  coverage wording (historical backfill in progress; results may be
  incomplete).
- Migrate to `mcp.server.mcpserver.MCPServer` and bound the dependency to
  `mcp>=2,<3` to avoid silently accepting the next incompatible major version.
- Explicitly report the package version during MCP initialization.
- Preserve the console entry point, configuration and ten tool names.
- Exercise every tool over real stdio against a local HTTP fixture, checking
  argument routing, defaults, blank cursors, JSON bodies and response content.
- Test SDK 2.0.0 and latest allowed 2.x in CI, including clean-wheel installs.
- Retain 0.2.1 (published 2026-10-08) as the SDK 1.x fallback.

## 0.2.1 (2026-10-08)

- Restrict the existing FastMCP implementation to MCP SDK 1.x
  (`mcp>=1.2.0,<2`) so a fresh install cannot resolve the incompatible SDK 2.x.
- Synchronize package, runtime, user-agent and MCP registry version metadata.
- Add installed-console-script stdio tests for initialization, the exact ten
  tools, a successful HTTP-backed call, local validation, and upstream errors.
- Test the built wheel in a clean environment on every CI Python version.

Release gate: merge and publish only after approval. After PyPI publication,
verify a fresh public install via initialize, tools/list and tools/call before
closing the tracking issue. Tests use only a loopback HTTP fixture; they do not
prove production authentication, entitlements or data coverage.
