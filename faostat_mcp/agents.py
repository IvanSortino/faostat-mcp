"""Register the `fs mcp` server with AI agents (Claude Code, Claude Desktop)."""

import json
import os
import pathlib
import platform
import shutil
import subprocess
from dataclasses import dataclass

SERVER_NAME = "faostat"


def _msix_desktop_dir() -> pathlib.Path | None:
    """Return the MSIX-virtualized Claude Desktop config dir on Windows, if installed."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    packages = pathlib.Path(local) / "Packages"
    if not packages.is_dir():
        return None
    for pkg in sorted(packages.glob("Claude_*")):
        if pkg.is_dir():
            return pkg / "LocalCache" / "Roaming" / "Claude"
    return None


def _desktop_config() -> pathlib.Path:
    home = pathlib.Path.home()
    system = platform.system()
    if system == "Darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if system == "Windows":
        msix = _msix_desktop_dir()
        if msix is not None:
            return msix / "claude_desktop_config.json"
        return pathlib.Path(os.environ.get("APPDATA", home)) / "Claude" / "claude_desktop_config.json"
    return home / ".config" / "Claude" / "claude_desktop_config.json"


def _claude_code_config() -> pathlib.Path:
    return pathlib.Path.home() / ".claude.json"


def same_command(registered: list[str] | None, command: str) -> bool:
    """True when `registered` runs `<command> mcp` (case/slash-insensitive on Windows)."""
    if not registered or len(registered) != 2 or registered[1] != "mcp":
        return False
    return os.path.normcase(os.path.normpath(registered[0])) == os.path.normcase(os.path.normpath(command))


@dataclass
class Agent:
    id: str
    name: str
    detected: bool  # the agent is installed on this machine
    command: list[str] | None  # current faostat entry ([command, *args]), None when absent


def _entry(config: pathlib.Path) -> list[str] | None:
    try:
        server = json.loads(config.read_text(encoding="utf-8-sig")).get("mcpServers", {}).get(SERVER_NAME)
    except (OSError, ValueError):
        return None
    return [server.get("command", ""), *server.get("args", [])] if server else None


def agents() -> list[Agent]:
    desktop = _desktop_config()
    desktop_detected = desktop.parent.exists() or (
        platform.system() == "Windows" and _msix_desktop_dir() is not None
    )
    return [
        Agent("claude-code", "Claude Code", shutil.which("claude") is not None, _entry(_claude_code_config())),
        Agent("claude-desktop", "Claude Desktop", desktop_detected, _entry(desktop)),
    ]


def install(agent_id: str, command: str) -> str:
    """Point the agent's `faostat` MCP entry at `<command> mcp`. Returns what changed."""
    if agent_id == "claude-code":
        claude = shutil.which("claude")
        if not claude:
            raise RuntimeError("Claude Code (`claude`) is not on PATH")
        subprocess.run(
            [claude, "mcp", "remove", "-s", "user", SERVER_NAME],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        subprocess.run(
            [claude, "mcp", "add", "-s", "user", SERVER_NAME, "--", command, "mcp"],
            check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return f"Claude Code: registered '{SERVER_NAME}' (user scope)"
    if agent_id == "claude-desktop":
        config = _desktop_config()
        data = json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}
        data.setdefault("mcpServers", {})[SERVER_NAME] = {"command": command, "args": ["mcp"]}
        config.parent.mkdir(parents=True, exist_ok=True)
        tmp = config.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(config)  # atomic: never leave a half-written config behind
        return f"Claude Desktop: registered '{SERVER_NAME}', restart Claude Desktop to load it"
    raise ValueError(f"unknown agent '{agent_id}' (use claude-code, claude-desktop or all)")
