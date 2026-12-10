#!/bin/sh
# Install the `fs` FAOSTAT CLI (with its MCP server) on macOS or Linux.
#   ./install.sh
# Python venv: $FS_HOME/venv (default ~/.local/share/fs-cli/venv).
# Link dir: $FS_INSTALL_DIR, else the first writable of /opt/homebrew/bin, /usr/local/bin, ~/.local/bin.
# AI agents: in a terminal you are asked which ones get the MCP server; without one, all detected.
#   FS_MCP_AGENTS=none (CLI only), claude-code, claude-desktop, a comma list, or all: no question.
# NO_COLOR=1 disables colours. pip output goes to a log, shown only when a step fails.
set -eu
cd "$(dirname "$0")"

# ── output helpers ────────────────────────────────────────────────────────────
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  TTY=1 B=$(printf '\033[1m') D=$(printf '\033[2m') G=$(printf '\033[32m') Y=$(printf '\033[33m') R=$(printf '\033[31m') X=$(printf '\033[0m')
else
  TTY='' B='' D='' G='' Y='' R='' X=''
fi
log="${TMPDIR:-/tmp}/fs-install.$$.log"
: >"$log"
start=$(date +%s)

tilde() { case "$1" in "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;; *) printf '%s' "$1" ;; esac; }
clear_line() { if [ -n "$TTY" ]; then printf '\r\033[K'; fi; }
row() { clear_line; printf '  %s %-15s %s\n' "$1" "$2" "$3"; }
pending() { if [ -n "$TTY" ]; then printf '  %s…%s %-15s %s%s%s' "$D" "$X" "$1" "$D" "${2:-}" "$X"; fi; }
ok() { row "${G}✓${X}" "$1" "$2"; }
warn() { row "${Y}!${X}" "$1" "$2"; }
skip() { row "${D}–${X}" "$1" "${D}$2${X}"; }
die() { # label, what failed, how to fix
  row "${R}✗${X}" "$1" "${R}$2${X}" >&2
  if [ -s "$log" ]; then
    printf '\n  %sLast lines of %s:%s\n' "$D" "$log" "$X" >&2
    tail -n 15 "$log" | sed 's/^/    /' >&2
  fi
  printf '\n  %s%s%s\n\n' "$B" "$3" "$X" >&2
  exit 1
}
run() { "$@" >>"$log" 2>&1; } # quiet, logged

printf '\n  %sfs%s %s· FAOSTAT CLI + MCP installer%s\n\n' "$B" "$X" "$D" "$X"

case "$(uname -s 2>/dev/null || echo '')" in
  MINGW*|MSYS*|CYGWIN*)
    die "Platform" "install.sh is for macOS and Linux" "On Windows, run in PowerShell: .\\install.ps1 (or: powershell -ExecutionPolicy Bypass -File .\\install.ps1)" ;;
esac

# ── 1. Python ─────────────────────────────────────────────────────────────────
python="${PYTHON:-python3}"
command -v "$python" >/dev/null 2>&1 ||
  die "Python" "$python not found" "Install Python 3.10+ (https://www.python.org/downloads/), or set PYTHON=/path/to/python3"
pyver=$("$python" -c 'import platform; print(platform.python_version())')
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
  die "Python" "$pyver is too old (needs 3.10+)" "Install Python 3.10+, or set PYTHON=/path/to/python3.10+"
ok "Python" "$pyver  ${D}$(tilde "$(command -v "$python")")${X}"

# ── 2. Virtualenv ─────────────────────────────────────────────────────────────
home="${FS_HOME:-$HOME/.local/share/fs-cli}"
venv="$home/venv"
if [ -x "$venv/bin/python" ]; then
  ok "Virtualenv" "$(tilde "$venv")  ${D}reused${X}"
else
  pending "Virtualenv" "creating…"
  run "$python" -m venv "$venv" || die "Virtualenv" "could not create $(tilde "$venv")" "Check the error above; on Debian/Ubuntu: sudo apt install python3-venv"
  ok "Virtualenv" "$(tilde "$venv")  ${D}created${X}"
fi

# ── 3. Dependencies + fs itself ───────────────────────────────────────────────
t=$(date +%s)
pending "Dependencies" "pip install, can take a minute…"
run "$venv/bin/python" -m pip install --upgrade pip &&
  run "$venv/bin/python" -m pip install . ||
  die "Dependencies" "pip install failed" "Fix the error above (network / proxy?), then re-run ./install.sh"
ok "Dependencies" "installed  ${D}$(($(date +%s) - t))s${X}"

pending "fs" "building this checkout…"
run "$venv/bin/python" -m pip install --no-deps --force-reinstall . || # picks up this checkout even at the same version
  die "fs" "build failed" "Fix the error above, then re-run ./install.sh"
version=$("$venv/bin/fs" --version 2>>"$log") || die "fs" "installed but does not run" "Re-run ./install.sh; if it persists, delete $(tilde "$home") and retry"
ok "fs" "${version#fs }  ${D}from $(basename "$PWD")/ ($(git rev-parse --short HEAD 2>/dev/null || echo checkout))${X}"

# ── 4. Command on PATH ────────────────────────────────────────────────────────
dest="${FS_INSTALL_DIR:-}"
if [ -z "$dest" ]; then
  for d in /opt/homebrew/bin /usr/local/bin "$HOME/.local/bin"; do
    if [ -d "$d" ] && [ -w "$d" ]; then dest="$d"; break; fi
  done
  dest="${dest:-$HOME/.local/bin}"
fi
if [ -e "$dest/fs" ] && [ ! -L "$dest/fs" ]; then
  die "Command" "$(tilde "$dest/fs") exists and is not an fs link" "Remove it, or install elsewhere: FS_INSTALL_DIR=~/.local/bin ./install.sh"
fi
mkdir -p "$dest"
ln -sfn "$venv/bin/fs" "$dest/fs"
ok "Command" "$(tilde "$dest/fs")"

restart_shell=''
case ":$PATH:" in
  *":$dest:"*) ok "PATH" "$(tilde "$dest")  ${D}already on PATH${X}" ;;
  *)
    line="export PATH=\"$dest:\$PATH\" # added by fs install"
    case "$(basename "${SHELL:-sh}")" in
      zsh) rc="$HOME/.zshrc" ;;
      bash) if [ "$(uname)" = Darwin ]; then rc="$HOME/.bash_profile"; else rc="$HOME/.bashrc"; fi ;;
      fish) rc="$HOME/.config/fish/config.fish"; line="fish_add_path \"$dest\" # added by fs install" ;;
      *) rc="$HOME/.profile" ;;
    esac
    if ! grep -qsF "$line" "$rc"; then
      mkdir -p "$(dirname "$rc")"
      printf '\n%s\n' "$line" >>"$rc"
      warn "PATH" "added $(tilde "$dest") to $(tilde "$rc")"
    else
      warn "PATH" "$(tilde "$dest") is in $(tilde "$rc"), not in this shell yet"
    fi
    restart_shell=1
    ;;
esac

# ── 5. MCP agents ─────────────────────────────────────────────────────────────
# FS_MCP_AGENTS wins; otherwise a terminal gets a menu, and a non-interactive run takes all detected.
agents="${FS_MCP_AGENTS:-}"
skip_reason="FS_MCP_AGENTS=none"
list=$("$dest/fs" mcp list --command "$dest/fs" 2>>"$log") || list=''
if [ -z "$agents" ] && [ -z "$list" ]; then
  agents=none skip_reason="no Claude Code or Claude Desktop found; later: fs mcp install --agent <id>"
elif [ -z "$agents" ] && [ -t 0 ]; then
  tab=$(printf '\t')
  count=$(printf '%s\n' "$list" | wc -l | tr -d ' ')
  printf '  %s?%s %-15s %s\n' "$B" "$X" "MCP agents" "which agents should run the faostat MCP server?"
  i=0
  printf '%s\n' "$list" | while IFS="$tab" read -r _id name status; do
    i=$((i + 1))
    case "$status" in registered) status="${G}$status${X}" ;; *) status="${D}$status${X}" ;; esac
    printf '      %s%s%s  %-15s %s\n' "$B" "$i" "$X" "$name" "$status"
  done
  while :; do
    printf '    numbers (e.g. 1 2), %sa%s = all, %sn%s = none [a]: ' "$B" "$X" "$B" "$X"
    read -r answer || { answer=n; echo; } # EOF (Ctrl-D): register nothing
    case "$answer" in
      '' | a | A | all) agents=all; break ;;
      n | N | none) agents=none skip_reason="none chosen; later: fs mcp install"; break ;;
    esac
    agents='' valid=1
    for n in $(printf '%s' "$answer" | tr ',' ' '); do
      case "$n" in *[!0-9]* | '') valid='' ;; esac
      if [ -n "$valid" ] && [ "$n" -ge 1 ] && [ "$n" -le "$count" ]; then
        agents="$agents${agents:+,}$(printf '%s\n' "$list" | sed -n "${n}p" | cut -f1)"
      else
        valid=''
      fi
    done
    [ -n "$valid" ] && [ -n "$agents" ] && break
    printf '    %s!%s enter numbers from 1 to %s, a or n\n' "$Y" "$X" "$count"
  done
else
  agents="${agents:-all}"
fi

if [ "$agents" = none ]; then
  skip "MCP agents" "skipped ($skip_reason)"
else
  pending "MCP agents" "registering…"
  errs="$log.mcp"
  out=$("$dest/fs" mcp install --agent "$agents" --command "$dest/fs" 2>"$errs") || true
  clear_line
  printf '%s\n' "$out" | while IFS= read -r l; do
    [ -n "$l" ] || continue
    case "${l#*: }" in
      "none found"*) skip "${l%%: *}" "${l#*: }" ;;
      *) ok "${l%%: *}" "${l#*: }" ;;
    esac
  done
  while IFS= read -r l; do
    if [ -n "$l" ]; then warn "${l%%: *}" "${l#*: }  ${D}→ fs mcp install --agent ${l%%: *}${X}"; fi
  done <"$errs"
  rm -f "$errs"
fi

# ── done ──────────────────────────────────────────────────────────────────────
rm -f "$log"
printf '\n  %sDone in %ss.%s\n\n  Next\n' "$G" "$(($(date +%s) - start))" "$X"
if [ -n "$restart_shell" ]; then
  printf '    %-11s %s\n' "" "${Y}open a new terminal first${X} (or: export PATH=\"$dest:\$PATH\")"
fi
printf '    %s%-11s%s %s\n' "$B" "fs login" "$X" "save your FAOSTAT username and password in the keychain"
printf '    %s%-11s%s %s\n\n' "$B" "fs doctor" "$X" "check credentials, connection and MCP setup"
