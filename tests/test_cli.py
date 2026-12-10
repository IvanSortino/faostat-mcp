"""Offline tests for the `fs` CLI: generated commands, login/logout, mcp install, doctor."""

import json
import subprocess
import sys
from unittest.mock import patch

import pytest

import faostat_mcp.agents as agents_module
import faostat_mcp.client as client_module
import faostat_mcp.doctor as doctor_module
from faostat_mcp import cli, server


class _FakeKeyring:
    def __init__(self):
        self.store = {}

    def get_password(self, service, key):
        return self.store.get((service, key))

    def set_password(self, service, key, value):
        self.store[(service, key)] = value

    def delete_password(self, service, key):
        self.store.pop((service, key))

    def get_keyring(self):
        return self


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    kr = _FakeKeyring()
    monkeypatch.setattr(client_module, "keyring", kr)
    monkeypatch.setattr(doctor_module, "keyring", kr)
    monkeypatch.setattr(client_module, "_CREDENTIALS_FILE", tmp_path / "credentials.json")
    monkeypatch.setattr(client_module, "_token_manager", None)
    for var in ("FAOSTAT_USERNAME", "FAOSTAT_PASSWORD", "FAOSTAT_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    return kr


def _parser():
    return cli.build_parser(server.mcp._tool_manager.list_tools())


def test_every_tool_but_setup_is_a_command():
    commands = _parser()._subparsers._group_actions[0].choices
    for tool in server.mcp._tool_manager.list_tools():
        name = tool.name.removeprefix("faostat_").replace("_", "-")
        assert (name in commands) == (tool.name != "faostat_setup")
    assert {"login", "logout", "doctor", "mcp"} <= set(commands)


def test_tool_arguments_get_schema_types():
    args = _parser().parse_args(["get-data", "QCL", "--area", "114", "--limit", "5", "--show-flags", "--no-show-unit"])
    assert (args.domain_code, args.area, args.limit, args.show_flags, args.show_unit) == ("QCL", "114", 5, True, False)
    assert args.lang == "en" and args.year is None
    assert _parser().parse_args(["get-report-data", '{"a": 1}']).payload == {"a": 1}


def test_tool_call_prints_result_and_exit_code(capsys):
    with patch("faostat_mcp.server.faostat_get", return_value={"status": "ok"}):
        assert cli.main(["ping"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}

    with patch("faostat_mcp.server.faostat_get", side_effect=client_module.FAOSTATAuthError("nope")):
        assert cli.main(["ping"]) == 1

    with patch("faostat_mcp.server.faostat_get", side_effect=RuntimeError("Server error '500'\nmore")):
        assert cli.main(["ping"]) == 1
    assert capsys.readouterr().err == "error: RuntimeError: Server error '500'\n"


def test_login_saves_to_keychain_and_logout_removes(isolated, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt: "pw")
    with patch.object(client_module.TokenManager, "force_refresh", return_value="tok"):
        assert cli.main(["login", "--username", "u@fao.org"]) == 0
    assert isolated.store[("faostat-mcp", "password")] == "pw"

    assert cli.main(["logout"]) == 0
    assert isolated.store == {}


def test_mcp_install_desktop_keeps_other_servers(tmp_path, monkeypatch):
    config = tmp_path / "claude_desktop_config.json"
    config.write_text(json.dumps({"mcpServers": {"sws": {"command": "sws", "args": ["mcp"]}}, "other": 1}))
    monkeypatch.setattr(agents_module, "_desktop_config", lambda: config)

    assert cli.main(["mcp", "install", "--agent", "claude-desktop", "--command", "/bin/fs"]) == 0
    data = json.loads(config.read_text())
    assert data["mcpServers"]["faostat"] == {"command": "/bin/fs", "args": ["mcp"]}
    assert data["mcpServers"]["sws"]["command"] == "sws" and data["other"] == 1


def test_mcp_list_reports_status(monkeypatch, capsys):
    monkeypatch.setattr(agents_module, "agents", lambda: [
        agents_module.Agent("claude-code", "Claude Code", True, None),
        agents_module.Agent("claude-desktop", "Claude Desktop", True, ["/bin/fs", "mcp"]),
        agents_module.Agent("other", "Other", False, None),  # not installed, no entry: hidden
        agents_module.Agent("old", "Old", False, ["uvx", "faostat-mcp"]),
    ])
    assert cli.main(["mcp", "list", "--command", "/bin/fs"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "claude-code\tClaude Code\tnot set up",
        "claude-desktop\tClaude Desktop\tregistered",
        "old\tOld\truns uvx faostat-mcp",
    ]


@pytest.mark.parametrize("argv", [["--version"], ["doctor", "--help"], ["mcp", "install", "--help"]])
def test_builtin_commands_skip_server_import(argv):
    code = (
        "import sys\nfrom faostat_mcp import cli\n"
        f"try: cli.main({argv!r})\nexcept SystemExit: pass\n"
        "assert 'faostat_mcp.server' not in sys.modules, 'server was imported'"
    )
    subprocess.run([sys.executable, "-c", code], check=True, capture_output=True)


def test_doctor_reports_missing_login_with_fix(monkeypatch, capsys):
    monkeypatch.setattr(doctor_module, "agents", lambda: [])
    assert cli.main(["doctor", "--json"]) == 1
    checks = {c["check"]: c for c in json.loads(capsys.readouterr().out)}
    assert checks["source"]["status"] == "fail" and checks["source"]["fix"] == "fs login"
    assert checks["login"]["status"] == "fail"
