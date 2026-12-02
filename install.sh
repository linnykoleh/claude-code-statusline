#!/usr/bin/env bash
# Install cc-statusline, a status line for Claude Code, with one command:
#   curl -fsSL https://raw.githubusercontent.com/linnykoleh/claude-code-statusline/main/install.sh | bash
# From a clone:  ./install.sh
# Uninstall:     ./install.sh --uninstall   (or: curl ... | bash -s -- --uninstall)
#
# What it does, on macOS or Linux, with nothing but curl and without sudo:
#   1. Installs uv if it is missing: with mise, else Homebrew, else with uv's own installer into ~/.local/bin.
#   2. Installs the cc-statusline command with `uv tool install` into its own environment, with a Python that uv
#      downloads itself: neither Python nor git has to be on the computer.
#   3. Runs `cc-statusline install`: makes it Claude Code's status line (backing up ~/.claude/settings.json first)
#      and keeps the status line you had on top.
#   4. Puts the folder of the cc-statusline command on PATH, if it is not there yet.
# Running it again upgrades cc-statusline to the latest version.
set -euo pipefail

ARCHIVE="https://github.com/linnykoleh/claude-code-statusline/archive/refs/heads/main.tar.gz"
PACKAGE="claude-code-statusline-cli"
OLD_PACKAGE="cc-statusline"   # the package's old name; its cc-statusline command would clash with the new one

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }
has()  { command -v "$1" >/dev/null 2>&1; }
# a uv that runs: mise's shim for uv is on PATH even where mise has no uv version for it to run
uv_ok() { uv --version >/dev/null 2>&1; }

[ $# -le 1 ] || die "Unknown option: $2. Usage: install.sh [--uninstall]"
case "${1:-}" in
  '' | --uninstall) ;;
  -h | --help) echo "Usage: install.sh [--uninstall]   (without an option it installs or upgrades cc-statusline)"; exit 0 ;;
  *) die "Unknown option: $1. Usage: install.sh [--uninstall]" ;;
esac

ORIG_PATH="$PATH"   # the user's own PATH, to tell whether a new terminal finds what is installed here
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"   # where uv's installer puts uv
export PATH="$BIN:$PATH"
# tools installed by mise are reachable through its shims; $BIN stays first, so a uv installed there wins
if has mise; then export PATH="$BIN:$HOME/.local/share/mise/shims:$PATH"; fi
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/cc-statusline"
SETTINGS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"

tool_version() {   # tool_version <package>: its version when uv has it installed, else nothing
  # awk reads the whole list: with pipefail, `uv tool list | grep -q` fails when grep stops reading early
  uv_ok || return 0
  uv tool list 2>/dev/null | awk -v p="$1" '$1 == p { sub(/^v/, "", $2); print $2 }' || true
}

remove_tool() {   # remove_tool <package> [message] [hint]: uninstall the package if uv has it
  [ -n "$(tool_version "$1")" ] || return 0
  if uv tool uninstall "$1" >/dev/null 2>&1; then say "${2:-Removed $1}"
  else warn "Could not remove $1. Remove it with: uv tool uninstall $1${3:-}"; fi
}

if [ "${1:-}" = "--uninstall" ]; then
  # put the previous status line back while the command is still there; its folder may not be on PATH
  cmd=""
  if uv_ok && [ -x "$(uv tool dir --bin 2>/dev/null)/cc-statusline" ]; then cmd="$(uv tool dir --bin)/cc-statusline"
  elif has cc-statusline; then cmd="$(command -v cc-statusline)"; fi
  if [ -n "$cmd" ]; then "$cmd" uninstall
  elif grep -qs cc-statusline "$SETTINGS"; then
    hint=""
    if grep -qs '"base_command"' "$CONFIG_DIR/config.json"; then
      hint=" The status line you had before is base_command in $CONFIG_DIR/config.json."
    fi
    warn "cc-statusline was not found, so $SETTINGS was not changed and may still run it.$hint"
  fi
  remove_tool "$PACKAGE"
  remove_tool "$OLD_PACKAGE"
  if has cc-statusline; then
    if uv_ok; then
      warn "Another cc-statusline is still installed: $(command -v cc-statusline). If pipx installed it: pipx uninstall $PACKAGE"
    else
      warn "uv could not be run, so cc-statusline is still installed: $(command -v cc-statusline). Once uv runs, remove it with: uv tool uninstall $PACKAGE"
    fi
  fi
  if uv_ok; then say "Your settings stay in $CONFIG_DIR; uv stays installed."; else say "Your settings stay in $CONFIG_DIR."; fi
  exit 0
fi

# 1. uv
install_uv() {
  if has mise && mise use -g uv@latest >/dev/null 2>&1 && hash -r && uv_ok; then say "uv: installed with mise"; return; fi
  if has brew && brew install uv >/dev/null 2>&1 && hash -r && uv_ok; then say "uv: installed with Homebrew"; return; fi
  has curl || die "curl is required to install uv. Install curl or uv (https://docs.astral.sh/uv/) and run this script again."
  say "uv: installing into $BIN"
  # UV_NO_MODIFY_PATH: the PATH is set up at the end, once, for uv and cc-statusline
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

# 2. the cc-statusline command: from CC_STATUSLINE_REPO if set, else from this checkout if we are inside one,
# else from GitHub
src="$ARCHIVE"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)"
if [ -n "${CC_STATUSLINE_REPO:-}" ]; then src="$CC_STATUSLINE_REPO"
elif [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$script_dir/pyproject.toml" ] \
    && grep -q "^name = \"$PACKAGE\"" "$script_dir/pyproject.toml"; then src="$script_dir"; fi
# uv's own Python, never the system one: macOS without its developer tools has only a stub of python3.
# An older uv has no --managed-python but takes --python-preference only-managed.
python_flags=(--python-preference only-managed)
case "$(uv tool install --help 2>/dev/null || true)" in *--managed-python*) python_flags=(--managed-python) ;; esac
old="$(tool_version "$OLD_PACKAGE")"
before="$(tool_version "$PACKAGE")"
say "Installing cc-statusline from $src"
uv tool install --force --reinstall --quiet "${python_flags[@]}" "$src" \
  || die "Could not install cc-statusline from $src. Check the connection and run this script again."
after="$(tool_version "$PACKAGE")"
if [ -z "$before" ]; then say "Installed cc-statusline $after"
elif [ "$before" = "$after" ]; then say "cc-statusline $after reinstalled (already the latest version)"
else say "Upgraded cc-statusline $before -> $after"; fi
if [ -n "$old" ]; then
  # only once the new package is in place, so that a failed install leaves the old one working. Removing a
  # package removes its command too, and the command is the same, so it is linked again.
  remove_tool "$OLD_PACKAGE" "Removed the package $OLD_PACKAGE, whose cc-statusline command this one replaces" \
    ", then run this script again (it takes the cc-statusline command with it)"
  uv tool install --force --quiet "${python_flags[@]}" "$src" >/dev/null 2>&1 \
    || die "Could not link the cc-statusline command again. Run this script again."
fi

# 3. Claude Code's status line, by the command's full path: Claude Code finds it whatever its PATH is
bin_dir="$(uv tool dir --bin 2>/dev/null || echo "$BIN")"
bin_dir="$(cd "$bin_dir" 2>/dev/null && pwd || echo "$bin_dir")"   # e.g. ~/.local/share/../bin is ~/.local/bin
cmd="$bin_dir/cc-statusline"
[ -x "$cmd" ] || die "cc-statusline was not installed to $cmd"
# its folder first on PATH: `cc-statusline install` writes the command it finds on PATH into the settings
PATH="$bin_dir:$PATH" "$cmd" install

# 4. PATH: a new terminal has to find cc-statusline, and uv when it was put into $BIN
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
say "Done. The new status line appears on Claude Code's next update (send a message, or restart it)."
if [ -n "$new_terminal" ]; then say "To run cc-statusline yourself, open a new terminal."; fi
