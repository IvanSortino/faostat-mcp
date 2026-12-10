"""`fs doctor`: one scan of the tool, the credentials, the FAOSTAT connection and the MCP setup.
Every problem comes with its fix."""

import os
import platform
import shutil
import time
from dataclasses import dataclass

import httpx
import keyring

from . import __version__, client
from .agents import agents, same_command


@dataclass
class Check:
    group: str
    check: str
    status: str  # ok | warn | fail
    detail: str
    fix: str = ""


def _tool(fs_path: str | None) -> list[Check]:
    installer = r".\install.ps1" if platform.system() == "Windows" else "./install.sh"
    return [
        Check("Tool", "version", "ok", f"fs {__version__}, Python {platform.python_version()}"),
        Check("Tool", "fs on PATH", "ok", fs_path) if fs_path else
        Check("Tool", "fs on PATH", "warn", "fs is not on PATH", f"run {installer}, then open a new terminal"),
    ]


def _credentials() -> list[Check]:
    out = []
    backend = keyring.get_keyring()
    backend_name = f"{type(backend).__module__}.{type(backend).__name__}"
    if "fail" in backend_name or "null" in backend_name:
        out.append(Check("Credentials", "keychain", "warn", f"no usable keychain ({backend_name})",
                         "credentials fall back to a mode-600 file; install a keyring backend to avoid it"))
    else:
        out.append(Check("Credentials", "keychain", "ok", backend_name))

    try:
        user = keyring.get_password(client._KEYRING_SERVICE, "username")
        in_keychain = bool(user and keyring.get_password(client._KEYRING_SERVICE, "password"))
    except Exception:
        user, in_keychain = None, False
    cred_file = client._CREDENTIALS_FILE
    if os.getenv("FAOSTAT_USERNAME") and os.getenv("FAOSTAT_PASSWORD"):
        out.append(Check("Credentials", "source", "ok", f"environment variables ({os.environ['FAOSTAT_USERNAME']})"))
    elif in_keychain:
        out.append(Check("Credentials", "source", "ok", f"system keychain ({user})"))
    elif cred_file.exists():
        out.append(Check("Credentials", "source", "warn", f"plaintext file {cred_file}",
                         "fs login (moves them into the keychain)"))
    elif os.getenv("FAOSTAT_API_TOKEN"):
        out.append(Check("Credentials", "source", "warn", "FAOSTAT_API_TOKEN only: no renewal after 1 h", "fs login"))
    else:
        out.append(Check("Credentials", "source", "fail", "not logged in", "fs login"))

    if platform.system() != "Windows" and cred_file.exists() and cred_file.stat().st_mode & 0o077:
        out.append(Check("Credentials", "file perms", "warn",
                         f"{cred_file} has mode {cred_file.stat().st_mode & 0o777:o} (should be 600)",
                         f"chmod 600 {cred_file}"))
    return out


async def _connection() -> list[Check]:
    tm = client._get_token_manager()
    try:
        await tm.get_token()
        minutes = int((tm._expires_at - time.time()) / 60) if tm._expires_at else None
        login = Check("Connection", "login", "ok",
                      f"token valid for {minutes} min, renews automatically" if minutes is not None else "token valid")
    except client.FAOSTATAuthError as exc:
        return [Check("Connection", "login", "fail", str(exc), "fs login")]
    except httpx.HTTPError as exc:
        return [Check("Connection", "login", "fail", f"{client.BASE_URL} unreachable: {exc}",
                      "check the network / VPN")]
    try:
        await client.faostat_get("/ping")
        ping = Check("Connection", "API", "ok", f"{client.BASE_URL} answers")
    except Exception as exc:
        ping = Check("Connection", "API", "fail", f"{client.BASE_URL}: {exc}", "check the network / VPN, then retry")
    return [login, ping]


def _cache() -> list[Check]:
    host = os.getenv("REDIS_HOST_IP_ADDRESS")
    if not host:
        return [Check("Cache", "Redis", "ok", "not configured: disk + memory cache only")]
    where = f"{host}:{os.getenv('REDIS_HOST_PORT_NUMBER', '6379')}/{os.getenv('REDIS_DATABASE', '0')}"
    if client._get_redis_connector():
        return [Check("Cache", "Redis", "ok", f"{where} answers")]
    return [Check("Cache", "Redis", "fail", f"{where} unreachable or login refused (run `fs -v doctor` for the cause)",
                  "fix REDIS_HOST_IP_ADDRESS / REDIS_PASSWORD, or unset REDIS_HOST_IP_ADDRESS to disable Redis")]


def _mcp(fs_path: str | None) -> list[Check]:
    out = []
    for a in agents():
        fix = f"fs mcp install --agent {a.id}"
        if a.command is None:
            if a.detected:
                out.append(Check("MCP", a.name, "warn", "installed, faostat MCP not set up", fix))
            continue
        cmd = a.command[0]
        if not (shutil.which(cmd) or (os.path.isfile(cmd) and os.access(cmd, os.X_OK))):
            out.append(Check("MCP", a.name, "fail", f"{cmd} does not exist", fix))
        elif fs_path and not same_command(a.command, fs_path):
            out.append(Check("MCP", a.name, "warn", f"runs `{' '.join(a.command)}`, not `{fs_path} mcp`", fix))
        else:
            out.append(Check("MCP", a.name, "ok", " ".join(a.command)))
    if not out:
        out.append(Check("MCP", "agents", "warn", "no Claude Code or Claude Desktop found", "fs mcp install --agent <id>"))
    return out


async def run_checks() -> list[Check]:
    fs_path = shutil.which("fs")
    return [*_tool(fs_path), *_credentials(), *await _connection(), *_cache(), *_mcp(fs_path)]
