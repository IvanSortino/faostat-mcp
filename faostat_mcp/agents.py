"""Register the `fs mcp` server with AI agents (Claude Code, Claude Desktop)."""

import json
import os
import pathlib
import platform
import shutil
import subprocess
from dataclasses import dataclass

SERVER_NAME = "faostat"


def _desktop_config() -> pathlib.Path:
    home = pathlib.Path.home()
    system = platform.system()
    if system == "Darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if system == "Windows":
        return pathlib.Path(os.environ.get("APPDATA", home)) / "Claude" / "claude_desktop_config.json"
    return home / ".config" / "Claude" / "claude_desktop_config.json"


_CLAUDE_CODE_CONFIG = pathlib.Path.home() / ".claude.json"


@dataclass
class Agent:
    id: str
    name: str
    detected: bool  # the agent is installed on this machine
    command: list[str] | None  # current faostat entry ([command, *args]), None when absent


def _entry(config: pathlib.Path) -> list[str] | None:
    try:
        server = json.loads(config.read_text()).get("mcpServers", {}).get(SERVER_NAME)
    except (OSError, ValueError):
        return None
    return [server.get("command", ""), *server.get("args", [])] if server else None


def agents() -> list[Agent]:
    desktop = _desktop_config()
    return [
        Agent("claude-code", "Claude Code", shutil.which("claude") is not None, _entry(_CLAUDE_CODE_CONFIG)),
        Agent("claude-desktop", "Claude Desktop", desktop.parent.exists(), _entry(desktop)),
    ]


def install(agent_id: str, command: str) -> str:
    """Point the agent's `faostat` MCP entry at `<command> mcp`. Returns what changed."""
    if agent_id == "claude-code":
        claude = shutil.which("claude")
        if not claude:
            raise RuntimeError("Claude Code (`claude`) is not on PATH")
        subprocess.run([claude, "mcp", "remove", "-s", "user", SERVER_NAME], capture_output=True)
        subprocess.run(
            [claude, "mcp", "add", "-s", "user", SERVER_NAME, "--", command, "mcp"],
            check=True, capture_output=True, text=True,
        )
        return f"Claude Code: registered '{SERVER_NAME}' (user scope)"
    if agent_id == "claude-desktop":
        config = _desktop_config()
        data = json.loads(config.read_text()) if config.exists() else {}
        data.setdefault("mcpServers", {})[SERVER_NAME] = {"command": command, "args": ["mcp"]}
        config.parent.mkdir(parents=True, exist_ok=True)
        tmp = config.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        tmp.replace(config)  # atomic: never leave a half-written config behind
        return f"Claude Desktop: registered '{SERVER_NAME}', restart Claude Desktop to load it"
    raise ValueError(f"unknown agent '{agent_id}' (use claude-code, claude-desktop or all)")
