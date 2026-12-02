"""User settings in ~/.config/cc-statusline/config.json (all optional).

{
  "base_command": "the status line you had before; its output is shown above ours",
  "issue_url": "https://your-tracker/browse/{key}",   # makes the issue key from the branch a link
  "repo_dirs": ["~/code"],   # also count commits in every repo under these folders
  "lines": {"work": true, "agents": true, "usage": true, "week": true, "burn": true}
}
"""

from __future__ import annotations

import json
import os
from pathlib import Path

LINES = ("work", "agents", "usage", "week", "burn")


def config_path() -> Path:
    if os.environ.get("CC_STATUSLINE_CONFIG"):
        return Path(os.environ["CC_STATUSLINE_CONFIG"])
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "cc-statusline" / "config.json"


def load_config() -> dict:
    try:
        cfg = json.loads(config_path().read_text())
    except (OSError, ValueError):
        cfg = {}
    lines = {name: True for name in LINES}
    lines.update(cfg.get("lines") or {})
    cfg["lines"] = lines
    return cfg


def save_config(cfg: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
