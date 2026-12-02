"""cc-statusline: a Claude Code status line.

Claude Code runs `cc-statusline` and passes the session as JSON on stdin. It prints, under the
status line you already had (if any):

  PAY-512 │ +97 −37 │ 2 commits today
  Agents: 1 running · 4 done │ Explore ×3, Plan ×2 │ 1.8M tok · $4.20
  Today 42M tok · $21 (1.3× avg)  │  Last 30 days 610M tok · $340  │  Last 6 months 2.4B tok · $1.3k
  This week: 9 commits · 3 repos · $58
  Burn $6/h → ~$27 by 17:00

Heavy numbers are computed in the background and cached, so rendering stays fast.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

from cc_statusline import __version__, render
from cc_statusline.agents import agents_summary
from cc_statusline.config import config_path, load_config, save_config
from cc_statusline.pricing import load_prices
from cc_statusline.stats import read_summary, summarize, write_summary

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
PROJECTS_DIR = CLAUDE_DIR / "projects"
SETTINGS = CLAUDE_DIR / "settings.json"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "cc-statusline"

SUMMARY_MAX_AGE = 300   # seconds; usage, week and burn lines
AGENTS_MAX_AGE = 5      # seconds; agents line
BASE_TIMEOUT = 5        # seconds for the status line you had before
STALE_LOCK = 120        # seconds; an older refresh lock was left by a crashed run
NESTED_ENV = "CC_STATUSLINE_NESTED"  # set for the status line you had before: a cc-statusline in it prints nothing


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cc-statusline",
        description="A Claude Code status line: usage and cost, burn rate, agents, lines changed and commits.",
        epilog="Without a command it renders the status line from the session JSON on stdin (Claude Code does this).",
    )
    parser.add_argument("--version", action="version", version=f"cc-statusline {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("install", help="use cc-statusline as Claude Code's status line (keeps your current one on top)")
    sub.add_parser("uninstall", help="restore the status line you had before")
    sub.add_parser("refresh", help="recompute usage, cost and commits now")
    agents = sub.add_parser("refresh-agents", help=argparse.SUPPRESS)
    agents.add_argument("transcript")
    args = parser.parse_args(argv)

    if args.command == "install":
        return install()
    if args.command == "uninstall":
        return uninstall()
    if args.command == "refresh":
        return locked("summary", refresh_summary)
    if args.command == "refresh-agents":
        return locked(f"agents-{Path(args.transcript).stem}", lambda: refresh_agents(Path(args.transcript)))
    return render_statusline(sys.stdin.read() if not sys.stdin.isatty() else "{}")


# --- rendering (runs on every status line update, must be fast) ---

def render_statusline(raw: str) -> int:
    if os.environ.get(NESTED_ENV):
        return 0  # we run inside the status line shown above ours; the outer cc-statusline prints our lines once
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        data = {}
    cfg = load_config()
    lines: List[str] = []

    base = cfg.get("base_command")
    if base:
        out = run_base(base, raw)
        if out:
            lines.append(out)

    summary = read_summary(CACHE_DIR / "summary.json")
    if summary is None or time.time() - summary.get("generated", 0) > SUMMARY_MAX_AGE:
        spawn("refresh")

    show = cfg["lines"]
    if show["work"]:
        cwd = (data.get("workspace") or {}).get("current_dir") or data.get("cwd") or ""
        cost = data.get("cost") or {}
        commits = summary["commits_today"]["commits"] if summary else None
        lines.append(render.work_line(git_branch(cwd), cost.get("total_lines_added") or 0,
                                      cost.get("total_lines_removed") or 0, commits, cfg.get("issue_url", "")))
    if show["agents"] and data.get("transcript_path"):
        a = cached_agents(Path(data["transcript_path"]))
        if a:
            lines.append(render.agents_line(a))
    if summary:
        if show["usage"]:
            lines.append(render.usage_line(summary))
        if show["week"]:
            lines.append(render.week_line(summary))
        if show["burn"]:
            burn = render.burn_line(summary)
            if burn:
                lines.append(burn)

    print("\n".join(lines))
    return 0


def run_base(command: str, raw: str) -> str:
    try:
        r = subprocess.run(["bash", "-c", command], input=raw, capture_output=True, text=True, timeout=BASE_TIMEOUT,
                           env={**os.environ, NESTED_ENV: "1"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.rstrip("\n")


def git_branch(cwd: str) -> str:
    if not cwd or not os.path.isdir(cwd):
        return ""
    try:
        r = subprocess.run(["git", "-C", cwd, "branch", "--show-current"], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip()


def cached_agents(transcript: Path) -> Optional[dict]:
    path = CACHE_DIR / "agents" / f"{transcript.stem}.summary.json"
    try:
        age = time.time() - path.stat().st_mtime
        a = json.loads(path.read_text())
    except (OSError, ValueError):
        age, a = None, None
    if (age is None or age > AGENTS_MAX_AGE) and (transcript.with_suffix("") / "subagents").is_dir():
        spawn("refresh-agents", str(transcript))
    return a


def spawn(*args: str) -> None:
    """Run a refresh in the background, detached from the status line process."""
    try:
        subprocess.Popen([sys.executable, "-m", "cc_statusline", *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


# --- background refreshes ---

def locked(name: str, fn) -> int:
    """Run fn unless another process is already doing the same refresh. Only here is the cache folder created: the
    writers do not create it, so a refresh that outlives an uninstall cannot bring the cache back."""
    lock = CACHE_DIR / f".{name}.lock"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if time.time() - lock.stat().st_mtime > STALE_LOCK:  # left over from a crashed run
            lock.rmdir()
    except OSError:
        pass
    try:
        lock.mkdir()
    except OSError:
        return 0
    try:
        fn()
    except FileNotFoundError:
        if CACHE_DIR.exists():
            raise
        # the folder is gone: uninstall removed it while we ran, and our results go with it
    finally:
        try:
            lock.rmdir()
        except FileNotFoundError:
            pass
    if sys.executable and not os.path.exists(sys.executable):  # uv removed our environment while we ran
        remove_cache()
    return 0


def remove_cache() -> None:
    """Remove the cache folder. It is renamed away first, in one step, so that a refresh writing at that moment finds
    no folder instead of keeping the removal from finishing."""
    gone = CACHE_DIR.with_name(f".{CACHE_DIR.name}-removed-{os.getpid()}")
    try:
        CACHE_DIR.rename(gone)
    except FileNotFoundError:
        return
    except OSError:
        gone = CACHE_DIR  # cannot rename it: remove it where it is
    shutil.rmtree(gone, ignore_errors=True)


def refresh_summary() -> None:
    cfg = load_config()
    summary = summarize(PROJECTS_DIR, CACHE_DIR, load_prices(CACHE_DIR), repo_dirs=cfg.get("repo_dirs"))
    write_summary(CACHE_DIR / "summary.json", summary)


def refresh_agents(transcript: Path) -> None:
    a = agents_summary(transcript, CACHE_DIR, load_prices(CACHE_DIR))
    path = CACHE_DIR / "agents" / f"{transcript.stem}.summary.json"
    if a is None:
        return
    path.parent.mkdir(exist_ok=True)  # only inside an existing cache folder: uninstall may have removed it
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(a))
    tmp.replace(path)


# --- install / uninstall ---

def own_command() -> str:
    return shutil.which("cc-statusline") or str(Path(sys.argv[0]).absolute())


def is_ours(command: str) -> bool:
    """Whether a status line command runs cc-statusline itself, by any path or by its bare name, also with
    VAR=value words, or env, exec, command or nohup, in front of it."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    while words and (words[0] in ("env", "exec", "command", "nohup") or words[0].startswith("-")
                     or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", words[0])):
        words = words[1:]
    return bool(words) and os.path.basename(os.path.expanduser(words[0])) == "cc-statusline"


def short(command: str) -> str:
    return command[:80] + ("…" if len(command) > 80 else "")


def read_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text())
    except FileNotFoundError:
        return {}


def write_settings(settings: dict) -> None:
    """Back up Claude Code's settings and write them; settings that would not change are left alone."""
    try:
        if SETTINGS.exists() and read_settings() == settings:
            return
    except ValueError:
        pass
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    if SETTINGS.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup, n = SETTINGS.with_name(f"settings.json.bak-{stamp}"), 0
        while backup.exists():  # a second change in the same second keeps the first backup
            n += 1
            backup = SETTINGS.with_name(f"settings.json.bak-{stamp}-{n}")
        shutil.copy2(SETTINGS, backup)
        print(f"Backed up {SETTINGS} to {backup}")
    SETTINGS.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")


def load_settings_and_config() -> Optional[tuple]:
    """Claude Code's settings and ours, or None, after saying which file to fix, when one cannot be read safely."""
    try:
        settings = read_settings()
        if not isinstance(settings, dict):
            raise ValueError
    except ValueError:
        print(f"{SETTINGS} is not valid JSON; fix it and run again.", file=sys.stderr)
        return None
    try:
        cfg = load_config(strict=True)
    except ValueError as e:
        print(f"{e}; fix it and run again.", file=sys.stderr)
        return None
    return settings, cfg


def status_line_of(settings: dict) -> dict:
    status_line = settings.get("statusLine")
    return status_line if isinstance(status_line, dict) else {}


def install() -> int:
    loaded = load_settings_and_config()
    if loaded is None:
        return 1
    settings, cfg = loaded
    me = own_command()
    status_line = status_line_of(settings)
    current = status_line.get("command") or ""
    if current and not is_ours(current):  # the status line you have now goes on top, replacing an older one
        if cfg.get("base_command") != current:
            print(f"Your current status line stays on top: {short(current)}")
        cfg["base_command"] = current
    elif is_ours(cfg.get("base_command") or ""):
        del cfg["base_command"]  # it would run cc-statusline inside itself
    elif cfg.get("base_command") and not current:
        print(f"Your earlier status line stays on top: {short(cfg['base_command'])} "
              f"(remove base_command from {config_path()} to hide it)")
    save_config(cfg)
    settings["statusLine"] = {**status_line, "type": "command", "command": me}  # keeps keys such as padding
    write_settings(settings)
    print(f"Claude Code now uses {me} as its status line. Settings: {config_path()}")
    spawn("refresh")
    return 0


def uninstall() -> int:
    loaded = load_settings_and_config()
    if loaded is None:
        return 1
    settings, cfg = loaded
    status_line = status_line_of(settings)
    current = status_line.get("command") or ""
    base = cfg.get("base_command") or ""
    if is_ours(current):
        if base and not is_ours(base):
            settings["statusLine"] = {**status_line, "type": "command", "command": base}
            print(f"Restored your previous status line: {short(base)}")
        else:
            settings.pop("statusLine", None)
            print("Removed the status line from Claude Code settings.")
        write_settings(settings)
    elif current:
        print(f"Claude Code's status line is not cc-statusline, so it stays as it is: {short(current)}")
    remove_cache()  # a refresh still running cannot write it back: see locked()
    return 0
