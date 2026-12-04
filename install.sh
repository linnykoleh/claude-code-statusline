#!/usr/bin/env bash
# Install claude-code-statusline, a status line for Claude Code, with one command:
#   curl -fsSL https://raw.githubusercontent.com/linnykoleh/claude-code-statusline/main/install.sh | bash
# From a clone:  ./install.sh
# Uninstall:     ./install.sh --uninstall   (or: curl ... | bash -s -- --uninstall)
#
# What it does, on macOS or Linux, with nothing but curl and without sudo:
#   1. Installs uv if it is missing: with mise, else Homebrew, else with uv's own installer into ~/.local/bin.
#   2. Installs the claude-code-statusline command with `uv tool install` into its own environment, with a Python
#      that uv downloads itself: neither Python nor git has to be on the computer.
#   3. Runs `claude-code-statusline install`: makes it Claude Code's status line (backing up
#      ~/.claude/settings.json first) and keeps the status line you had, for --uninstall to put back.
#   4. Puts the folder of the claude-code-statusline command on PATH, if it is not there yet.
# Running it again upgrades claude-code-statusline to the latest version.
set -euo pipefail

ARCHIVE="https://github.com/linnykoleh/claude-code-statusline/archive/refs/heads/main.tar.gz"
PACKAGE="claude-code-statusline-cli"
OLD_PACKAGE="cc-statusline"   # the package's old name: an install of it has the old command, cc-statusline

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }
has()  { command -v "$1" >/dev/null 2>&1; }
# a uv that runs: mise's shim for uv is on PATH even where mise has no uv version for it to run
uv_ok() { uv --version >/dev/null 2>&1; }

[ $# -le 1 ] || die "Too many arguments: $*. Usage: install.sh [--uninstall]"
case "${1:-}" in
  '' | --uninstall) ;;
  -h | --help)
    echo "Usage: install.sh [--uninstall]   (without an option it installs or upgrades claude-code-statusline)"
    exit 0 ;;
  *) die "Unknown option: $1. Usage: install.sh [--uninstall]" ;;
esac

ORIG_PATH="$PATH"   # the user's own PATH, to tell whether a new terminal finds what is installed here
BIN="$(printf '%s' "${XDG_BIN_HOME:-$HOME/.local/bin}" | tr -s /)"   # where uv's installer puts uv
BIN="${BIN%/}"   # one spelling: HOME may end with a slash
export PATH="$BIN:$PATH"
MISE_SHIMS="${MISE_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/mise}/shims"
mise_active() {   # mise is set up in the user's shell, so a new terminal finds what it installs
  has mise || return 1
  [ -n "${MISE_SHELL:-}" ] && return 0
  case ":$ORIG_PATH:" in *":$MISE_SHIMS:"* | *":$MISE_SHIMS/:"* | *"mise/shims:"* | *"mise/shims/:"*) return 0 ;; esac
  return 1
}
# what mise installed is reachable through its shims, but only count it when a new terminal finds it too
# (--uninstall also needs a uv that only mise has); $BIN stays first, so a uv installed there wins
if mise_active || [ "${1:-}" = --uninstall ]; then export PATH="$BIN:$MISE_SHIMS:$PATH"; fi
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/claude-code-statusline"
OLD_CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/cc-statusline"   # where versions before 0.2.0 keep them
SETTINGS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"

tool_version() {   # tool_version <package>: its version when uv has it installed, else nothing
  # awk reads the whole list: with pipefail, `uv tool list | grep -q` fails when grep stops reading early
  uv_ok || return 0
  uv tool list 2>/dev/null | awk -v p="$1" '$1 == p { sub(/^v/, "", $2); print $2 }' || true
}

provides() {   # provides <package> <command>: whether uv has the package installed with that command
  local commands
  commands="$(uv_ok && uv tool list 2>/dev/null | awk -v p="$1" '!/^- / { here = ($1 == p) } here && /^- / { print $2 }' || true)"
  case $'\n'"$commands"$'\n' in *$'\n'"$2"$'\n'*) return 0 ;; *) return 1 ;; esac
}

config_folder() {   # where the settings are: in the new folder, or, until the new command has run, in the old one
  if [ ! -d "$CONFIG_DIR" ] && [ -d "$OLD_CONFIG_DIR" ]; then printf '%s' "$OLD_CONFIG_DIR"; else printf '%s' "$CONFIG_DIR"; fi
}

version_ge() {   # version_ge 0.2.0 0.1.9: true when the first version is the same or newer
  awk -v a="$1" -v b="$2" 'BEGIN { split(a, x, "."); split(b, y, ".")
    for (i = 1; i <= 3; i++) { if (x[i] + 0 > y[i] + 0) exit 0; if (x[i] + 0 < y[i] + 0) exit 1 }
    exit 0 }'
}

uninstall_tool() {   # uninstall_tool <package>: remove it with uv, also when its environment is broken and unlisted
  local out
  uv_ok || return 0
  if out="$(uv tool uninstall "$1" 2>&1)"; then say "Removed $1"
  else case "$out" in *"is not installed"*) ;; *) warn "Could not remove $1: $out" ;; esac; fi
}

remove_tool() {   # remove_tool <package> [message] [hint]: uninstall the package if uv has it
  [ -n "$(tool_version "$1")" ] || return 0
  if uv tool uninstall "$1" >/dev/null 2>&1; then say "${2:-Removed $1}"
  else warn "Could not remove $1. Remove it with: uv tool uninstall $1${3:-}"; fi
}

if [ "${1:-}" = "--uninstall" ]; then
  # put the previous status line back while the command is still there; its folder may not be on PATH. An install
  # of a version before 0.2.0 has only the old command, cc-statusline: its uninstall does the same
  tool_bin=""
  if uv_ok; then tool_bin="$(uv tool dir --bin 2>/dev/null || true)"; fi
  cmd=""
  for name in claude-code-statusline cc-statusline; do
    if [ -n "$tool_bin" ] && [ -x "$tool_bin/$name" ]; then cmd="$tool_bin/$name"
    elif has "$name"; then cmd="$(command -v "$name")"; fi
    if [ -n "$cmd" ]; then break; fi
  done
  if [ -n "$cmd" ]; then "$cmd" uninstall
  elif grep -qsE 'claude-code-statusline|cc-statusline' "$SETTINGS"; then
    hint=""
    folder="$(config_folder)"
    if grep -qs '"previous_command": *"[^"]' "$folder/config.json"; then
      hint=" The status line you had before is previous_command in $folder/config.json."
    elif ! grep -qs '"previous_command"' "$folder/config.json" && grep -qs '"base_command"' "$folder/config.json"; then
      hint=" The status line you had before is base_command in $folder/config.json."  # kept there by 0.1.0
    fi
    warn "claude-code-statusline was not found, so $SETTINGS was not changed and may still run it.$hint"
  fi
  uninstall_tool "$PACKAGE"
  if provides "$OLD_PACKAGE" cc-statusline; then remove_tool "$OLD_PACKAGE"; fi
  for name in claude-code-statusline cc-statusline; do
    has "$name" || continue
    left="$(command -v "$name")"
    case "$(readlink "$left" 2>/dev/null || true)" in
      *"/uv/tools/$PACKAGE/"*) warn "uv could not be run, so $name is still installed: $left. Once uv runs, remove it with: uv tool uninstall $PACKAGE" ;;
      *"/uv/tools/$OLD_PACKAGE/"*) warn "uv could not be run, so the old package is still installed: $left. Once uv runs, remove it with: uv tool uninstall $OLD_PACKAGE" ;;
      *"/pipx/venvs/$PACKAGE/"*) warn "$name is also installed with pipx: $left. Remove it with: pipx uninstall $PACKAGE" ;;
      *) warn "Another program named $name is still installed: $left" ;;
    esac
  done
  if uv_ok; then say "Your settings stay in $(config_folder); uv stays installed."; else say "Your settings stay in $(config_folder)."; fi
  exit 0
fi

# 1. uv
install_uv() {
  if mise_active && mise use -g uv@latest >/dev/null 2>&1 && hash -r && uv_ok; then say "uv: installed with mise"; return; fi
  if has brew && brew install uv >/dev/null 2>&1 && hash -r && uv_ok; then say "uv: installed with Homebrew"; return; fi
  has curl || die "curl is required to install uv. Install curl or uv (https://docs.astral.sh/uv/) and run this script again."
  say "uv: installing into $BIN"
  # UV_NO_MODIFY_PATH: the PATH is set up at the end, once, for uv and claude-code-statusline
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$BIN" UV_NO_MODIFY_PATH=1 sh >/dev/null \
    || die "Could not install uv. Install it manually (https://docs.astral.sh/uv/) and run this script again."
  hash -r
  uv_ok || die "uv was installed into $BIN but cannot be run from there."
}
if uv_ok; then say "uv: found"; else install_uv; fi

# git: the issue key and the commit counts. On macOS without the developer tools /usr/bin/git is only a stub.
if ! has git || { [ "$(uname -s)" = Darwin ] && [ "$(command -v git)" = /usr/bin/git ] && ! xcode-select -p >/dev/null 2>&1; }; then
  hint=""
  if [ "$(uname -s)" = Darwin ]; then hint=" Install it with: xcode-select --install"; fi
  warn "git was not found: without it the issue key from the branch is not shown and the commit counts stay at 0.$hint"
fi

# 2. the claude-code-statusline command: from CLAUDE_CODE_STATUSLINE_REPO if set, else from this checkout if we are
# inside one, else from GitHub
src="$ARCHIVE"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)"
if [ -n "${CLAUDE_CODE_STATUSLINE_REPO:-}" ]; then src="$CLAUDE_CODE_STATUSLINE_REPO"
elif [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$script_dir/pyproject.toml" ] \
    && grep -q "^name = \"$PACKAGE\"" "$script_dir/pyproject.toml"; then src="$script_dir"; fi
# uv's own Python, never the system one: macOS without its developer tools has only a stub of python3.
# An older uv has no --managed-python but takes --python-preference only-managed.
python_flags=(--python-preference only-managed)
case "$(uv tool install --help 2>/dev/null || true)" in *--managed-python*) python_flags=(--managed-python) ;; esac
old=""   # the old package: its cc-statusline command is not the status line once this one is installed
if provides "$OLD_PACKAGE" cc-statusline; then old=1; fi
before="$(tool_version "$PACKAGE")"
say "Installing claude-code-statusline from $src"
uv tool install --force --reinstall --quiet "${python_flags[@]}" "$src" \
  || die "Could not install claude-code-statusline from $src. Check the connection and run this script again."
after="$(tool_version "$PACKAGE")"
if [ -z "$before" ]; then say "Installed claude-code-statusline $after"
elif [ "$before" = "$after" ]; then say "claude-code-statusline $after reinstalled (already the latest version)"
elif ! version_ge "$before" "$after"; then say "Upgraded claude-code-statusline $before -> $after"
elif ! version_ge "$after" "$before"; then say "Downgraded claude-code-statusline $before -> $after"
else say "Changed claude-code-statusline $before -> $after"; fi

# 3. Claude Code's status line, by the command's full path: Claude Code finds it whatever its PATH is
bin_dir="$(uv tool dir --bin 2>/dev/null || echo "$BIN")"
bin_dir="$(cd "$bin_dir" 2>/dev/null && pwd || echo "$bin_dir")"   # e.g. ~/.local/share/../bin is ~/.local/bin
cmd="$bin_dir/claude-code-statusline"
[ -x "$cmd" ] || die "claude-code-statusline was not installed to $cmd"
# its folder first on PATH: `claude-code-statusline install` writes the command it finds on PATH into the settings
PATH="$bin_dir:$PATH" "$cmd" install
if [ -n "$old" ]; then
  # only now, so that a failed install leaves the old package working
  remove_tool "$OLD_PACKAGE" "Removed the package $OLD_PACKAGE: claude-code-statusline replaces its cc-statusline command"
fi

# 4. PATH: a new terminal has to find claude-code-statusline, and uv when it was put into $BIN
on_path() {   # on_path <dir>: whether the user's own PATH has it, with or without a trailing slash
  case ":$ORIG_PATH:" in *":$1:"* | *":$1/:"*) return 0 ;; *) return 1 ;; esac
}
new_terminal=""
if ! on_path "$bin_dir"; then
  # with the user's PATH: uv leaves the shell's profile alone when the folder is on the PATH of this script
  if out="$(PATH="$ORIG_PATH" "$(command -v uv)" tool update-shell 2>&1)"; then
    case "$out" in
      *"already in PATH"*) ;;   # it is, under another spelling of the same folder
      *) say "Added $bin_dir to PATH in your shell's profile"; new_terminal=1 ;;
    esac
  elif [[ "$out" == *"already up-to-date"* ]]; then   # added by an earlier run, in a terminal opened before it
    new_terminal=1
  else
    warn "$bin_dir is not on your PATH. Add it to PATH in your shell's profile, then open a new terminal."
  fi
fi
if [ "$(command -v uv)" = "$BIN/uv" ] && [ "$BIN" != "$bin_dir" ] && ! on_path "$BIN"; then
  warn "uv is in $BIN, which is not on your PATH. Add it to PATH in your shell's profile."
fi
# another program named claude-code-statusline: Claude Code runs this one by its full path, a terminal the first
# on PATH
# (a pipe, not < <(...): macOS /bin/sh, for `curl ... | sh`, has no process substitution)
if [ -n "$new_terminal" ]; then term_path="$bin_dir:$ORIG_PATH"; else term_path="$ORIG_PATH"; fi
{ PATH="$term_path" type -a -P claude-code-statusline 2>/dev/null || true; } | while IFS= read -r other; do
  if ! [ "$other" -ef "$cmd" ]; then
    warn "Another program named claude-code-statusline is installed: $other. Claude Code runs $cmd;" \
         "a terminal runs the one that comes first on PATH."
    break
  fi
done
say "Done. The new status line appears on Claude Code's next update (send a message, or restart it)."
if [ -n "$new_terminal" ]; then say "To run claude-code-statusline yourself, open a new terminal."; fi
