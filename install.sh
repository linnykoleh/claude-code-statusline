#!/usr/bin/env bash
# Install cc-statusline with one command:
#   curl -fsSL https://raw.githubusercontent.com/linnykoleh/cc-statusline/main/install.sh | bash
# From a clone:  ./install.sh
# Uninstall:     ./install.sh --uninstall   (or: curl ... | bash -s -- --uninstall)
#
# What it does:
#   1. Installs uv if it is missing (with mise, else Homebrew).
#   2. Installs cc-statusline with `uv tool install` into its own isolated environment.
#   3. Runs `cc-statusline install`: points Claude Code's status line at it (backing up
#      ~/.claude/settings.json first) and keeps the status line you had on top.
# Running it again upgrades cc-statusline to the latest version.
set -euo pipefail

REPO="${CC_STATUSLINE_REPO:-git+https://github.com/linnykoleh/cc-statusline}"

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }
has()  { command -v "$1" >/dev/null 2>&1; }

if has mise; then export PATH="$HOME/.local/share/mise/shims:$PATH"; fi

if [ "${1:-}" = "--uninstall" ]; then
  if has cc-statusline; then cc-statusline uninstall; fi
  if has uv && uv tool list 2>/dev/null | grep -q '^cc-statusline '; then
    uv tool uninstall cc-statusline >/dev/null && say "Removed cc-statusline"
  fi
  say "Your settings stay in ~/.config/cc-statusline; uv stays installed."
  exit 0
fi

if has uv; then say "uv: found"
elif has mise && mise use -g uv@latest >/dev/null 2>&1 && has uv; then say "uv: installed with mise"
elif has brew && brew install uv >/dev/null && has uv; then say "uv: installed with Homebrew"
else die "Could not install uv. Install it (https://docs.astral.sh/uv/) and run this script again."
fi
has git || say "git not found: the commit counts will stay at 0"

src="$REPO"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)"
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$script_dir/pyproject.toml" ]; then src="$script_dir"; fi
say "Installing cc-statusline from $src"
uv tool install --force --reinstall --quiet "$src"

bin="$(uv tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")/cc-statusline"
[ -x "$bin" ] || die "cc-statusline was not installed to $bin"
"$bin" install
say "Done. The new status line appears on Claude Code's next update (send a message, or restart it)."
