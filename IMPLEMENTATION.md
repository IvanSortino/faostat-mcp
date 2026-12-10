# FAOSTAT MCP — API Parity Implementation Plan

Tracks implementation of missing FAOSTAT Developer Portal (`docs/faostat_openapi.yaml`) endpoints and parameters in `faostat-mcp`.

## Parallel Agent Coordination Protocol

1. **Read before claiming**: Re-read this file before touching code.
2. **Claim one item at a time**: Set `Status` = `IN_PROGRESS`, `Owner` = your agent ID (e.g. `antigravity`, `claude`, `codex`), and `Updated` = ISO timestamp (`YYYY-MM-DD HH:MM`), then save immediately before editing source files.
3. **Avoid file/region collisions**:
   - **Lane A (`faostat_mcp/client.py`)**: `T8`, `T9`
   - **Lane B (`faostat_mcp/server.py`)**: `T1`–`T7` — if two agents work on `server.py` concurrently, claim tasks in **disjoint sections** (see `Target Scope` below) and keep test additions in dedicated test classes/functions at the bottom of `tests/test_unit.py`.
4. **Verify before closing**: Run `pytest tests/test_unit.py tests/test_cli.py` and confirm all tests pass. Update `README.md` / `COMMANDS.md` if tool signatures or tool lists change.
5. **Close or hand off**: Set `Status` = `DONE` (add short notes/commit) or `BLOCKED` (explain why).

---

## Status Board

| ID | Task | Lane / Target Scope | Status | Owner | Updated | Notes |
|----|------|---------------------|--------|-------|---------|-------|
| **T1** | New tool: `GET /{lang}/updates/{domain_code}/` | `server.py` (Documents/Updates §, ~L930-950) | `DONE` | claude | 2026-12-10 17:58 | `faostat_list_updates`; live API 500s on /updates/* (server-side) |
| **T2** | `faostat_get_data`: `List1Codes`–`List9Codes` + server-side `output_type=csv` | `server.py` (`faostat_get_data`, L514-631) | `DONE` | claude | 2026-12-10 17:58 | `list_codes` dict (List1–9Codes) + `response_format="server_csv"` (limit/fields ignored); live-verified |
| **T3** | `faostat_get_datasize`: `List1Codes`–`List9Codes`, `domain_codes`, `null_values`, `no_records` | `server.py` (`faostat_get_datasize`, L635-680) | `DONE` | claude | 2026-12-10 17:58 | `list_codes`, `domain_codes` (comma→array), `null_values`, `no_records`; /datasize 500s live even w/o new params (pre-existing) |
| **T4** | `faostat_get_dimensions`: `full` & `report_code` | `server.py` (`faostat_get_dimensions`, L294-305) | `DONE` | claude | 2026-12-10 17:58 | `full`, `report_code`; live-verified (`parameter`=ListNCodes) |
| **T5** | `faostat_get_codes`: `show_lists`, `whitelist`, `blacklist`, `report_code` | `server.py` (`faostat_get_codes` & `_code_table`, L313-344, L459-466) | `DONE` | claude | 2026-12-10 17:58 | filters bypass `_code_table` (stays unfiltered); live-verified |
| **T6** | `faostat_get_rankings`: `rank_type`, `filter_list`, `List1Codes`–`List9Codes`, `domain_codes` | `server.py` (`faostat_get_rankings`, L954-998) | `DONE` | claude | 2026-12-10 17:58 | `rank_type` (case-normalized ASC/DESC), `filter_list`, `domain_codes`, `list_codes`; /rankings 500s live (pre-existing) |
| **T7** | Discovery filters: `section`, `whitelist`, `blacklist` | `server.py` (`faostat_list_groups`, `faostat_groups_and_domains`, `faostat_list_domains`, L247-290) | `DONE` | claude | 2026-12-10 17:58 | `section` (validated), `whitelist`/`blacklist`; live-verified |
| **T8** | `TokenManager`: handle `RefreshToken` from `/auth/login` | `client.py` (`TokenManager`, L346-435) | `DONE` | agy | 2026-12-10 17:58 | Verified no `/auth/refresh` route (CloudFront 401; `/auth/login` requires user+pass); stored `RefreshToken` + tests |
| **T9** | Global `datasource` query param support | `client.py` (`_DEFAULT_PARAMS` / `faostat_get` / `faostat_post`, L33, L598-659) | `DONE` | agy | 2026-12-10 17:58 | Added `FAOSTAT_DATASOURCE` + `datasource=` kwarg via `_build_params`; omitted by default |

> Status values: `TODO` | `IN_PROGRESS` | `DONE` | `BLOCKED`

---

## Task Specifications

### T1 — `GET /{lang}/updates/{domain_code}/` (Domain History Updates)
- **OpenAPI**: `operationId: get_updates`, path `/{lang}/updates/{domain_code}/`
- **Response fields**: `data[]` items with `Date_Update`, `DomainCode`, `Note`, `Update_Type`.
- **Implementation**:
  - Add `@_tool()` `faostat_list_updates(domain_code: str, lang: str = DEFAULT_LANG) -> str` (or `faostat_get_updates` — keep naming consistent with `faostat_list_documents` / `faostat_list_bulk_downloads`).
  - Cache via `caching_manager.get_data` / `set_data` keyed on `domain_code`, `lang`.
  - Handle `(FAOSTATAuthError, FAOSTATRateLimitError, FAOSTATServerError)` identically to peer tools.
  - Note: `cli.py` auto-registers tools from `mcp._tool_manager.list_tools()`; verify `tests/test_cli.py`.
- **Tests**: Unit test mocked response + cache hit + error handling.

### T2 — `faostat_get_data`: `List1Codes`–`List9Codes` & Server-Side CSV
- **OpenAPI**: `GET /{lang}/data/{domain_code}` accepts `List1Codes`..`List9Codes` (comma-separated strings), `output_type` (`objects` | `csv`), plus existing `area`/`element`/`item`/`year`.
- **Implementation**:
  - Support filtering arbitrary dimensions beyond `area`/`element`/`item`/`year` (e.g., `list_codes: dict[str, str] | None` or explicit `list1_codes`..`list9_codes` / `extra_params` — check CLI `argparse` compatibility in `faostat_mcp/cli.py` since `cli.py` inspects tool parameter annotations!).
  - Include new filter params in `arg_dict` cache key and `params`.
  - Support server-side CSV (`output_type="csv"`): handle non-JSON text response cleanly without tripping `faostat_get`'s JSON warning (coordinate with `client.py` or return raw text when `output_type="csv"`). Preserve `limit` / truncation behavior or document bypass for raw CSV.
- **Tests**: Unit tests for `List1Codes`..`List9Codes` forwarding, cache-key isolation, and server-side CSV output.

### T3 — `faostat_get_datasize`: Full OpenAPI Parameters
- **OpenAPI**: `POST /{lang}/datasize/` accepts `domain_codes` (array), `List1Codes`–`List9Codes`, `no_records` (int, default `1`), `null_values` (bool, default `false`), `output_type`.
- **Implementation**:
  - Extend `faostat_get_datasize` signature (preserving backward-compatible `domain_code`, `area`, `element`, `item`, `year`, `*_cs`) with `domain_codes`, `List1Codes`–`List9Codes` (matching T2's convention), `null_values`, and `no_records`.
  - Include all new params in `arg_dict` cache key and request payload.
- **Tests**: Unit tests verifying payload serialization and backward compatibility.

### T4 — `faostat_get_dimensions`: `full` & `report_code`
- **OpenAPI**: `GET /{lang}/dimensions/{domain_code}/` accepts `full: bool = False` (returns `subdimensions`, `coding_systems`, `parameter`, `options`) and `report_code: str | None = None`.
- **Implementation**:
  - Add optional `full: bool = False` and `report_code: str | None = None` to `faostat_get_dimensions`.
  - Pass non-None / truthy query params to `faostat_get` and include both in `arg_dict` cache key.
- **Tests**: Unit tests for default call, `full=True`, and `report_code` forwarding + distinct cache keys.

### T5 — `faostat_get_codes`: `show_lists`, `whitelist`, `blacklist`, `report_code`
- **OpenAPI**: `GET /{lang}/codes/{id}/{domain_code}/` accepts `show_lists: bool = True`, `whitelist: str | None`, `blacklist: str | None`, `report_code: str | None`.
- **Implementation**:
  - Add optional `show_lists: bool = True`, `whitelist: str | None = None`, `blacklist: str | None = None`, `report_code: str | None = None` to `faostat_get_codes` and thread through `_code_table` (or pass params cleanly without polluting the unfiltered `_code_table` cache used by `_unknown_codes` / `faostat_search_codes`).
  - Include all params in cache keys.
- **Tests**: Unit tests for param forwarding and ensuring `_unknown_codes` still uses full unfiltered code table.

### T6 — `faostat_get_rankings`: `rank_type`, `filter_list`, `List1Codes`–`List9Codes`, `domain_codes`
- **OpenAPI**: `POST /{lang}/rankings/` accepts `rank_type` (`ASC` | `DESC`), `filter_list` (int), `List1Codes`–`List9Codes`, `domain_codes`, `limit`.
- **Implementation**:
  - Validate `rank_type` against `("ASC", "DESC")` when provided (case-normalized or strict).
  - Add optional `rank_type`, `filter_list`, `domain_codes`, and `List1Codes`–`List9Codes` (matching T2/T3 convention).
  - Include all new params in `arg_dict` cache key and POST payload.
- **Tests**: Unit tests for `rank_type="ASC"`, `rank_type="DESC"`, invalid `rank_type` error, and extra params.

### T7 — Discovery Filters (`section`, `whitelist`, `blacklist`)
- **OpenAPI**:
  - `GET /{lang}/groupsanddomains`: `section` (`download` | `browse` | `compare`)
  - `GET /{lang}/groups/`: `whitelist`, `blacklist`
  - `GET /{lang}/domains/{group_code}/`: `whitelist`, `blacklist`
- **Implementation**:
  - Add `section: str | None = None` (validate against `("download", "browse", "compare")` when set) to `faostat_groups_and_domains`.
  - Add `whitelist: str | None = None`, `blacklist: str | None = None` to `faostat_list_groups` and `faostat_list_domains`.
  - Include new params in `arg_dict` cache keys and pass via `params=` to `faostat_get`.
- **Tests**: Unit tests for valid/invalid `section`, `whitelist`/`blacklist` query params, and cache isolation.

### T8 — `TokenManager`: `RefreshToken` Support
- **OpenAPI**: `POST /auth/login` returns `AuthenticationResult.{AccessToken, ExpiresIn, IdToken, RefreshToken, TokenType}`. Portal notes refresh token lasts 5 days of inactivity.
- **Pre-implementation check**: Verify whether `faostatservices.fao.org/api/v1` exposes a refresh endpoint (e.g. `/auth/refresh` — not listed in `faostat_openapi.yaml`) or accepts `RefreshToken` directly.
- **Implementation**:
  - Store `RefreshToken` in `TokenManager` after `_login()`.
  - If a refresh endpoint exists, use it in `get_token()` / `force_refresh()` before falling back to credential re-login; if no server refresh route exists, document findings and mark `BLOCKED` or keep fallback cleanly.
- **Tests**: Unit tests covering refresh-token path + fallback to `/auth/login` on refresh failure.

### T9 — Global `datasource` Query Parameter
- **OpenAPI**: Nearly all `GET`/`POST` endpoints accept optional `datasource` query param (schema enum currently `["production"]`).
- **Implementation**:
  - Support optional `FAOSTAT_DATASOURCE` env var in `client.py` (added to `_DEFAULT_PARAMS` when set) and/or optional `datasource: str | None = None` override in `faostat_get` / `faostat_post`.
- **Tests**: Unit test verifying `datasource` omitted by default and forwarded when configured.

---

## Activity Log

| Timestamp | Agent | Task | Action |
|-----------|-------|------|--------|
| 2026-12-10 17:53 | antigravity | — | Created `IMPLEMENTATION.md` with T1–T9 specs & coordination protocol |
| 2026-12-10 18:05 | claude | T1–T9 | Split: claude→T2–T6 (data/datasize/rankings/dimensions/codes, shared List1–9 convention); agy→T1,T7 (server.py top & documents §) + T8,T9 (client.py) |
| 2026-12-10 18:10 | claude | T1–T9 | Re-split per user: claude→Lane B (T1–T7); Lane A (T8,T9) released to TODO for agy |
| 2026-12-10 17:58 | agy | T8, T9 | Completed Lane A in `client.py`, `.env.example`, `tests/test_client_parity.py`; 134 tests pass |
| 2026-12-10 17:58 | claude | T1–T7 | Lane B done in `server.py` + 8 tests at bottom of `tests/test_unit.py`; README/COMMANDS updated; unit+cli suite green |
