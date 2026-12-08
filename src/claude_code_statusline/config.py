"""User settings in ~/.config/claude-code-statusline/config.json (all optional).

{
  "issue_url": "https://your-tracker/browse/{key}",   # makes the issue key in the branch name a link
  "repo_dirs": ["~/code"],   # also count commits in every repo under these folders
  "lines": {"session": true, "context": true, "tools": true, "agents": true, "todos": true,
            "work": true, "project": true, "all_projects": true, "usage": true, "week": true, "burn": true},
  "base_command": "another status line command, shown above ours",
  "previous_command": "the status line you had before installing; uninstall puts it back",
  "refresh_interval_added": true   # install gave the status line a refreshInterval; uninstall takes it out again
}
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from claude_code_statusline import OLD_NAME

# all_projects turns off the whole "All projects" section; usage, week and burn its lines one by one
LINES = ("session", "context", "tools", "agents", "todos", "work", "project", "all_projects", "usage", "week", "burn")


def config_path() -> Path:
    if os.environ.get("CLAUDE_CODE_STATUSLINE_CONFIG"):
        return Path(os.environ["CLAUDE_CODE_STATUSLINE_CONFIG"])
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "claude-code-statusline" / "config.json"


def adopt_old_folder(folder: Path) -> None:
    """Move what versions before 0.2.0 kept in the folder named cc-statusline to this one, once: only when this one
    does not exist yet, so that nothing in it is overwritten. Quietly, since what the status line prints is what
    Claude Code shows."""
    old = folder.with_name(OLD_NAME)
    try:
        if not os.path.lexists(folder) and old.is_dir():
            old.rename(folder)
    except OSError:
        pass  # another run moved it first, or it cannot be moved: it stays where it is


def load_config(strict: bool = False) -> dict:
    """The settings, with every line on unless turned off. A file that is not a valid JSON object counts as empty,
    or, with strict (before the file is written back), raises ValueError so that it is not overwritten. The first
    load moves the folder of versions before 0.2.0 to the new name, unless the environment names the file."""
    if not os.environ.get("CLAUDE_CODE_STATUSLINE_CONFIG"):
        adopt_old_folder(config_path().parent)
    try:
        cfg = json.loads(config_path().read_text())
    except FileNotFoundError:
        cfg = {}
    except (OSError, ValueError):
        if strict:
            raise ValueError(f"{config_path()} is not valid JSON")
        cfg = {}
    if not isinstance(cfg, dict):
        if strict:
            raise ValueError(f"{config_path()} is not a JSON object")
        cfg = {}
    lines = {name: True for name in LINES}
    lines.update(cfg.get("lines") or {})
    cfg["lines"] = lines
    return cfg


def save_config(cfg: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
