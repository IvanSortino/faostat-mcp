"""`fs`: the FAOSTAT command line. Data commands are generated from the MCP tools, so the CLI
and the MCP server (`fs mcp`) always expose the same operations."""

import argparse
import asyncio
import dataclasses
import functools
import getpass
import json
import logging
import os
import shutil
import sys

from . import __version__

_HIDDEN_TOOLS = {"faostat_setup"}  # replaced by `fs login` (no password on the command line)
_CONVERT = {"integer": int, "number": float, "object": json.loads, "array": json.loads}


def _print_result(result: str) -> int:
    """Print a tool result; exit code 1 when it reports an error."""
    try:
        data = json.loads(result)
    except ValueError:
        print(result)  # CSV or plain text
        return 0
    print(json.dumps(data, indent=2, ensure_ascii=False) if sys.stdout.isatty() else result)
    failed = isinstance(data, dict) and ("error" in data or data.get("status") == "error")
    return 1 if failed else 0


def _call_tool(tool, names: list[str], args: argparse.Namespace) -> int:
    os.environ.setdefault("FAOSTAT_NO_UPDATE_CHECK", "1")
    try:
        result = asyncio.run(tool.fn(**{n: getattr(args, n) for n in names}))
    except Exception as exc:  # e.g. an API 5xx the tool does not catch: one line, not a traceback
        print(f"error: {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}", file=sys.stderr)
        return 1
    return _print_result(result)


def _add_tool_command(sub, tool) -> None:
    schema = tool.parameters
    props, required = schema.get("properties", {}), set(schema.get("required", []))
    summary = (tool.description or "").strip().split("\n")[0]
    sp = sub.add_parser(tool.name.removeprefix("faostat_").replace("_", "-"),
                        help=summary, description=tool.description)
    for name, spec in props.items():
        typ = next((s.get("type") for s in spec.get("anyOf", [spec]) if s.get("type") != "null"), "string")
        conv = _CONVERT.get(typ, str)
        default = spec.get("default")
        if name in required:
            sp.add_argument(name, type=conv, metavar=name.upper())
        elif typ == "boolean":
            sp.add_argument(f"--{name.replace('_', '-')}", dest=name,
                            action=argparse.BooleanOptionalAction, default=default)
        else:
            sp.add_argument(f"--{name.replace('_', '-')}", dest=name, type=conv, default=default,
                            help=None if default is None else f"default: {default}")
    sp.set_defaults(run=functools.partial(_call_tool, tool, list(props)))


def _login(args: argparse.Namespace) -> int:
    from . import server
    username = args.username or input("FAOSTAT username (email): ").strip()
    password = getpass.getpass("FAOSTAT password: ")
    os.environ.setdefault("FAOSTAT_NO_UPDATE_CHECK", "1")
    result = json.loads(asyncio.run(server.faostat_setup(username, password)))
    print(result["message"], file=sys.stdout if result["status"] == "ok" else sys.stderr)
    return 0 if result["status"] == "ok" else 1


def _logout(_args: argparse.Namespace) -> int:
    from .client import _delete_credentials_from_storage
    _delete_credentials_from_storage()
    print("Removed the FAOSTAT credentials from the keychain (and any fallback file).")
    if os.getenv("FAOSTAT_USERNAME") or os.getenv("FAOSTAT_API_TOKEN"):
        print("Note: FAOSTAT_USERNAME / FAOSTAT_API_TOKEN are still set in the environment.")
    return 0


_MARK = {"ok": "✓", "warn": "!", "fail": "✗"}


def _doctor(args: argparse.Namespace) -> int:
    from .doctor import run_checks
    checks = asyncio.run(run_checks())
    if args.json:
        print(json.dumps([dataclasses.asdict(c) for c in checks], indent=2))
    else:
        width = max(len(c.check) for c in checks)
        group = None
        for c in checks:
            if c.group != group:
                group = c.group
                print(f"\n{group}")
            print(f"  {_MARK[c.status]} {c.check.ljust(width)}  {c.detail}" + (f"  → {c.fix}" if c.fix else ""))
        fails = sum(c.status == "fail" for c in checks)
        warns = sum(c.status == "warn" for c in checks)
        print(f"\n{fails} failing, {warns} warning" + ("" if fails or warns else " — all good"))
    return 1 if any(c.status == "fail" for c in checks) else 0


def _mcp_serve(_args: argparse.Namespace) -> int:
    from . import server
    logging.getLogger().setLevel(logging.INFO)  # MCP logs go to stderr, read by the agent
    server.main()
    return 0


def _mcp_install(args: argparse.Namespace) -> int:
    from .agents import agents, install
    ids = [a.id for a in agents() if a.detected] if args.agent == "all" else args.agent.split(",")
    if not ids:
        print("MCP agents: none found (CLI only); run `fs mcp install --agent <id>` later")
        return 0
    rc = 0
    for agent_id in ids:
        try:
            print(install(agent_id.strip(), args.command))
        except Exception as exc:
            print(f"{agent_id}: {str(exc).strip() or type(exc).__name__}", file=sys.stderr)
            rc = 1
    return rc


def _mcp_list(args: argparse.Namespace) -> int:
    """One tab-separated line per agent that is installed or has a faostat entry: id, name, status."""
    from .agents import agents, same_command
    for a in agents():
        if a.command is None and not a.detected:
            continue
        status = ("not set up" if a.command is None else
                  "registered" if same_command(a.command, args.command) else
                  f"runs {' '.join(a.command)}")
        print(f"{a.id}\t{a.name}\t{status}")
    return 0


def _default_fs_path() -> str:
    found = shutil.which("fs")
    if found:
        return found
    exe = os.path.abspath(sys.argv[0])
    if os.name == "nt" and not exe.lower().endswith(".exe") and os.path.exists(exe + ".exe"):
        return exe + ".exe"
    return exe


def build_parser(tools) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fs", description="FAOSTAT from the command line, and as an MCP server (`fs mcp`).")
    p.add_argument("--version", action="version", version=f"fs {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="show log messages")
    sub = p.add_subparsers(title="commands", metavar="<command>", required=True)

    sp = sub.add_parser("login", help="save your FAOSTAT username and password in the system keychain")
    sp.add_argument("--username", help="account email (asked when omitted)")
    sp.set_defaults(run=_login)
    sub.add_parser("logout", help="remove the stored credentials").set_defaults(run=_logout)
    sp = sub.add_parser("doctor", help="check the tool, credentials, connection and MCP setup")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp.set_defaults(run=_doctor)

    sp = sub.add_parser("mcp", help="run the MCP server on stdio (`fs mcp install` registers it with agents)")
    sp.set_defaults(run=_mcp_serve)
    mcp_sub = sp.add_subparsers(metavar="<action>")
    fs_path = _default_fs_path()
    ip = mcp_sub.add_parser("install", help="register `fs mcp` with Claude Code / Claude Desktop")
    ip.add_argument("--agent", default="all", help="claude-code, claude-desktop, a comma list, or all detected (default)")
    ip.add_argument("--command", default=fs_path, help="the fs executable the agents run (default: fs on PATH)")
    ip.set_defaults(run=_mcp_install)
    lp = mcp_sub.add_parser("list", help="agents found on this machine and their faostat status (tab-separated)")
    lp.add_argument("--command", default=fs_path, help="the fs executable expected in the agents (default: fs on PATH)")
    lp.set_defaults(run=_mcp_list)

    for tool in tools:
        if tool.name not in _HIDDEN_TOOLS:
            _add_tool_command(sub, tool)
    return p


_BUILTINS = {"login", "logout", "doctor", "mcp"}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    verbose = "-v" in argv or "--verbose" in argv
    # Before importing the server, so its import-time logs (e.g. no Redis) stay quiet.
    logging.basicConfig(level=logging.INFO if verbose else logging.ERROR,
                        format="%(levelname)s %(name)s: %(message)s")
    command = next((a for a in argv if not a.startswith("-")), None)
    # On Windows, piped/redirected stdio defaults to cp1252 and crashes on UTF-8 data and doctor glyphs.
    # Leave stdio untouched when running `fs mcp` (the MCP server manages its own UTF-8 stream).
    if command != "mcp" or len(argv) > argv.index("mcp") + 1:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
    if command in _BUILTINS or (command is None and "--version" in argv):
        tools = []  # skip loading the server (mcp, pydantic): ~0.2 s faster
    else:
        from . import server
        tools = server.mcp._tool_manager.list_tools()
    args = build_parser(tools).parse_args(argv)
    try:
        return args.run(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
