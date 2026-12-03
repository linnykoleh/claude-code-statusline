"""User settings in ~/.config/cc-statusline/config.json (all optional).

{
  "issue_url": "https://your-tracker/browse/{key}",   # makes the issue key in the branch name a link
  "repo_dirs": ["~/code"],   # also count commits in every repo under these folders
  "lines": {"session": true, "context": true, "tools": true, "agents": true, "todos": true,
            "work": true, "usage": true, "week": true, "burn": true},
  "base_command": "another status line command, shown above ours",
  "previous_command": "the status line you had before installing; uninstall puts it back"
}
"""

from __future__ import annotations

import json
import os
from pathlib import Path

LINES = ("session", "context", "tools", "agents", "todos", "work", "usage", "week", "burn")


def config_path() -> Path:
    if os.environ.get("CC_STATUSLINE_CONFIG"):
        return Path(os.environ["CC_STATUSLINE_CONFIG"])
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "cc-statusline" / "config.json"


def load_config(strict: bool = False) -> dict:
    """The settings, with every line on unless turned off. A file that is not a valid JSON object counts as empty,
    or, with strict (before the file is written back), raises ValueError so that it is not overwritten."""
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
