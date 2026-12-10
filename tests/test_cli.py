"""Offline tests for the `fs` CLI: generated commands, login/logout, mcp install, doctor."""

import json
import ntpath
import os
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


def test_mcp_install_desktop_handles_utf8_and_bom(tmp_path, monkeypatch):
    config = tmp_path / "claude_desktop_config.json"
    config.write_bytes("\ufeff".encode("utf-8") + json.dumps({"note": "Côte d'Ivoire"}).encode("utf-8"))
    monkeypatch.setattr(agents_module, "_desktop_config", lambda: config)

    cmd = r"C:\Users\José\AppData\Local\fs-cli\bin\fs.exe"
    assert cli.main(["mcp", "install", "--agent", "claude-desktop", "--command", cmd]) == 0
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["note"] == "Côte d'Ivoire"
    assert data["mcpServers"]["faostat"] == {"command": cmd, "args": ["mcp"]}


def test_desktop_config_windows_standard_and_msix(tmp_path, monkeypatch):
    monkeypatch.setattr(agents_module.platform, "system", lambda: "Windows")
    appdata = tmp_path / "Roaming"
    local = tmp_path / "Local"
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(local))

    assert agents_module._desktop_config() == appdata / "Claude" / "claude_desktop_config.json"

    msix_pkg = local / "Packages" / "Claude_pzs8sxrjxfjjc"
    msix_pkg.mkdir(parents=True)
    expected = msix_pkg / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json"
    assert agents_module._desktop_config() == expected
    monkeypatch.setattr(agents_module.shutil, "which", lambda _name: None)
    desktop = next(a for a in agents_module.agents() if a.id == "claude-desktop")
    assert desktop.detected is True


def test_same_command_windows_case_and_slashes(monkeypatch):
    monkeypatch.setattr(agents_module.os, "path", ntpath)
    assert agents_module.same_command([r"C:\Users\Alice\fs.exe", "mcp"], r"c:/users/alice/fs.EXE")
    assert not agents_module.same_command([r"C:\Users\Alice\fs.exe", "serve"], r"C:\Users\Alice\fs.exe")


def test_doctor_windows_skips_chmod_and_suggests_ps1(tmp_path, monkeypatch, capsys):
    cred = client_module._CREDENTIALS_FILE
    cred.write_text(json.dumps({"username": "u", "password": "p"}), encoding="utf-8")
    if os.name != "nt":
        cred.chmod(0o644)
    monkeypatch.setattr(doctor_module.platform, "system", lambda: "Windows")
    monkeypatch.setattr(doctor_module.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor_module, "agents", lambda: [])

    async def _no_conn():
        return []

    monkeypatch.setattr(doctor_module, "_connection", _no_conn)
    cli.main(["doctor", "--json"])
    checks = {c["check"]: c for c in json.loads(capsys.readouterr().out)}
    assert "file perms" not in checks
    assert r".\install.ps1" in checks["fs on PATH"]["fix"]


def test_cli_unicode_output_survives_cp1252_pipe():
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "cp1252"
    code = (
        "from unittest.mock import patch\n"
        "import faostat_mcp.doctor as d\n"
        "from faostat_mcp import cli\n"
        "async def fake_checks():\n"
        "    return [d.Check('Tool', 'ok', 'ok', 'Côte d\\'Ivoire'), d.Check('Tool', 'bad', 'fail', 'err', 'fix')]\n"
        "with patch('faostat_mcp.doctor.run_checks', side_effect=fake_checks):\n"
        "    assert cli.main(['doctor']) == 1\n"
    )
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True)
    assert res.returncode == 0, res.stderr.decode("utf-8", errors="replace")
    out = res.stdout.decode("utf-8")
    assert "✓" in out and "✗" in out and "→" in out and "Côte d'Ivoire" in out
