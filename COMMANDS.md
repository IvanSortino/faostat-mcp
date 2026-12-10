# `fs` commands

`fs` is the FAOSTAT command line. The same binary runs the MCP server (`fs mcp`), and every MCP tool is
also a CLI command: `faostat_get_data` → `fs get-data`. Run `fs <command> --help` for the live reference.

- [Install](#install)
- [Setup: login, logout, doctor](#setup)
- [MCP server](#mcp-server)
- [Catalogue: groups, domains, dimensions, codes](#catalogue)
- [Data](#data)
- [Definitions and metadata](#definitions-and-metadata)
- [Reports](#reports)
- [Output, exit codes, environment](#output-exit-codes-environment)

## Install

```bash
# macOS / Linux
./install.sh
```

```powershell
# Windows (PowerShell; if script execution is blocked: powershell -ExecutionPolicy Bypass -File .\install.ps1)
.\install.ps1
```

| Variable | Effect |
|---|---|
| `FS_HOME` | where the Python venv goes (default `~/.local/share/fs-cli` on macOS/Linux, `%LOCALAPPDATA%\fs-cli` on Windows) |
| `FS_INSTALL_DIR` | where `fs` goes (default: first writable of `/opt/homebrew/bin`, `/usr/local/bin`, `~/.local/bin` on macOS/Linux; `%LOCALAPPDATA%\fs-cli\bin` on Windows) |
| `FS_MCP_AGENTS` | skips the agent question: `none` (CLI only), `claude-code`, `claude-desktop`, a comma list, or `all`. Unset: a terminal shows a menu of the agents found (numbers, `a` = all, `n` = none; Enter = all); a non-interactive run registers all found. |
| `PYTHON` | Python 3.10+ interpreter used to build the venv (default `python3` on macOS/Linux, auto-detected `py -3` / `python` on Windows) |
| `NO_COLOR` | plain output |

Re-run `./install.sh` (or `.\install.ps1` on Windows) after `git pull` to update.

## Setup

| Command | What it does |
|---|---|
| `fs login [--username EMAIL]` | asks for username (if not given) and password, validates them against FAOSTAT, saves them in the system keychain. The access token (valid 1 h) then renews automatically. |
| `fs logout` | removes the stored credentials (keychain and any fallback file) |
| `fs doctor [--json]` | checks tool, keychain, credential source, login + token lifetime, API, MCP registration; each problem shows its fix. Exit 1 if any check fails. |
| `fs --version` | prints the version |
| `fs -v <command>` | shows log messages (token renewals, cache, retries) |

Credentials are looked up in this order: `FAOSTAT_API_TOKEN` (static, no renewal) → `FAOSTAT_USERNAME` + `FAOSTAT_PASSWORD`
→ system keychain → `~/.config/faostat-mcp/credentials.json` (fallback where no keychain exists; moved into the keychain when one is available).

## MCP server

| Command | What it does |
|---|---|
| `fs mcp` | runs the MCP server on stdio (what the AI agents start) |
| `fs mcp install [--agent ID] [--command PATH]` | registers `faostat` → `<PATH> mcp` in the agents. `ID`: `claude-code`, `claude-desktop`, a comma list, or `all` detected (default). `PATH` defaults to `fs` on PATH. |
| `fs mcp list [--command PATH]` | agents on this machine and their status: `registered`, `not set up`, or `runs <other command>` (tab-separated) |

Claude Code gets a user-scope server (`claude mcp add -s user`); Claude Desktop gets an entry in
`claude_desktop_config.json` (restart Claude Desktop afterwards). Other servers in those configs are kept.

## Catalogue

| Command | What it does |
|---|---|
| `fs list-groups` | top-level groups (Production, Trade, Food Security, …) |
| `fs groups-and-domains` | full tree of groups and their domains |
| `fs list-domains GROUP_CODE` | domains (datasets) in a group, e.g. `fs list-domains Q` |
| `fs get-dimensions DOMAIN_CODE [--full]` | the filters a domain has (area, element, item, year, …); `--full` adds subdimensions and coding systems |
| `fs search-codes DOMAIN_CODE DIMENSION_ID QUERY [--limit 25]` | find filter codes by name; says whether the match is unique |
| `fs get-codes DIMENSION_ID DOMAIN_CODE [--limit 0]` | all filter codes of a dimension (`0` = all). Note the order: dimension first. |
| `fs resolve-name KIND NAME` | find a definition by name when the domain is unknown; `KIND`: `region`, `country`, `indicator` |

```bash
fs search-codes QCL area kenya          # → code 114, unique match
fs search-codes QCL item wheat
fs get-codes element QCL                # Production filter = 2510
fs resolve-name country "Côte d'Ivoire"
```

## Data

### `fs get-data DOMAIN_CODE [filters] [output options]`

| Option | Meaning |
|---|---|
| `--area`, `--element`, `--item`, `--year` | filter codes; several values comma-separated (`--area 114,79 --year 2022,2023`) |
| `--area-cs`, `--element-cs`, `--item-cs`, `--year-cs` | coding system of the codes, passed to the API. Codes are still validated against FAOSTAT's own codes, so e.g. `--area KEN --area-cs ISO3` is currently rejected. |
| `--filters JSON` | other dimensions by id, e.g. `--filters '{"reporterarea": "2", "partnerarea": "231"}'` for TM (ids from `get-dimensions`) |
| `--limit N` | rows returned (default 50; `0` = all) |
| `--response-format` | `compact` (default), `objects`, `csv`, or `server_csv` (FAOSTAT's own CSV, unchanged; ignores `--limit`/`--fields`) |
| `--fields A,B,C` | keep only these columns (e.g. `Area,Year,Value,Unit`) |
| `--show-codes` / `--no-show-codes` | add code columns (default off) |
| `--show-unit` / `--no-show-unit` | unit column (default on) |
| `--show-flags` / `--no-show-flags` | flag columns (default off) |
| `--null-values` / `--no-null-values` | include empty values (default off) |
| `--lang` | `en` (default), `fr`, `es`, … |

Element **filter** codes differ from **display** codes: QCL Production is `2510` in `get-data`, `5510` in `get-rankings`.
Unknown codes are refused before the API is called.

```bash
fs get-data QCL --area 114 --item 15 --element 2510 --year 2023 --response-format csv
fs get-data QCL --area 114,79 --item 15 --element 2510 --year 2022,2023 \
  --response-format csv --fields Area,Year,Value,Unit > wheat.csv
```

### Other data commands

| Command | What it does |
|---|---|
| `fs get-datasize DOMAIN_CODE [filters]` | number of rows a query would return; same filters as `get-data` (at least one); counted with `/data?no_records=true` |
| `fs get-rankings DOMAIN_CODE ELEMENT_CODE ITEM_CODE YEAR [--limit 10] [--rank-type DESC\|ASC] [--area 5000>] [--response-format compact\|objects\|csv]` | countries ranked by item/element/year; `ELEMENT_CODE` is a display code (QCL Production `5510`); `--area 5100>` ranks within Africa |
| `fs list-bulk-downloads DOMAIN_CODE` | full-domain ZIP/CSV archives |

## Definitions and metadata

| Command | What it does |
|---|---|
| `fs definition-types` | all definition types (areagroup, area, indicator, element, item, unit, flag, …) |
| `fs get-definition-type TYPE [--search TEXT] [--limit 100] [--response-format compact\|objects]` | FAO-wide definitions of one type, no domain needed, e.g. `fs get-definition-type areagroup --search africa` |
| `fs get-definitions DOMAIN_CODE` | all definitions of a domain |
| `fs get-definitions-by-type DOMAIN_CODE TYPE` | definitions of a domain, one type |
| `fs get-metadata DOMAIN_CODE` | methodology, sources, coverage, limitations |
| `fs get-metadata-print DOMAIN_CODE` | the same, simplified |
| `fs list-documents DOMAIN_CODE` | methodology papers, questionnaires |
| `fs list-updates DOMAIN_CODE` | update history of a domain (date, type, note) |

## Reports

| Command | What it does |
|---|---|
| `fs get-report-headers PAYLOAD` | column headers of a report; `PAYLOAD` is a JSON object |
| `fs get-report-data PAYLOAD` | report data for the same payload |

## Health

| Command | What it does |
|---|---|
| `fs ping` | API health check |
| `fs refresh-token` | force a new token now (normally automatic) |

## Output, exit codes, environment

- **Output**: JSON, pretty-printed in a terminal and compact when piped (`fs get-data … | jq`); `--response-format csv` prints CSV.
- **Exit codes**: `0` success; `1` when the result reports an error (unknown code, auth, rate limit, API failure, a failing `doctor` check); `130` on Ctrl-C. Errors print one line on stderr, no traceback.
- **Cache**: results are cached in memory, on disk (`~/.cache/faostat-mcp`, 24 h) and in Redis if configured, so a repeated command is instant.
- **Rate limit**: 2 requests/second, with automatic retries on network errors and HTTP 5xx.

| Variable | Effect |
|---|---|
| `FAOSTAT_USERNAME`, `FAOSTAT_PASSWORD` | credentials from the environment (override the keychain) |
| `FAOSTAT_API_TOKEN` | a fixed token, no renewal |
| `FAOSTAT_BASE_URL` | API base (default `https://faostatservices.fao.org/api/v1`) |
| `FAOSTAT_DEFAULT_LANG` | default `--lang` |
| `DISK_CACHE_TTL`, `MEM_CACHE_TTL`, `REDIS_CACHE_TTL` | cache lifetimes in seconds |
| `REDIS_HOST_IP_ADDRESS`, `REDIS_HOST_PORT_NUMBER`, `REDIS_DATABASE`, `REDIS_USERNAME`, `REDIS_PASSWORD` | optional Redis cache, used only when `REDIS_HOST_IP_ADDRESS` is set (2 s timeouts; on failure it falls back to disk + memory and `fs doctor` reports it) |
