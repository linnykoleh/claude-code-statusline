"""claude-code-statusline: a Claude Code status line.

Claude Code runs `claude-code-statusline` and passes the session as JSON on stdin. It prints:

  [Opus 5.5 xhigh] │ payments-api git:(PAY-512-refund-retries*) │ Refund retries │ ⏱ 2h 14m │ $12.40
  Context █████████░░░░░ 61% │ 5h ████░░░░░░░░░░ 28% (resets in 2h 45m) │ Week █████░░░░░░░░░ 38% (resets in 3d 4h)
  ◐ #12 1m 12s · $0.42 · out 42 tok/s │ ◐ Bash │ ✗ Bash │ ✓ Read ×6 │ ✓ Bash ×4 (1✗) │ ✓ Grep ×2
  Agents: ◐ 1 running: Explore · 4 done │ 1.8M tok · $4.20 │ Explore ×3, Plan ×2
  ▸ Add the retry limit (2/5)
  +97 −37 in 4 files │ 3 commits today │ PR #12 approved │ Tokens 1.9M (in 12k · out 210k · cache 1.7M)

  Project payments-api ────────────────────────────────────────────────────────────────────────
    987M tok · $1.3k · 61 sessions · 1h 48m with Claude · 5 commits · since 11 Jun
  All projects ────────────────────────────────────────────────────────────────────────────────
    Today 42M tok · $21 (1.3× avg)  │  Last 30 days 610M tok · $340  │  Last 6 months 2.4B tok · $1.3k
    This week: 9 commits · 3 repos · $58
    Burn $6/h → ~$27 by 17:00

The session's own numbers come from Claude Code and from its transcript, read from where the previous update stopped;
the history is summed up in the background and cached. So rendering stays fast.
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
from typing import List, Optional, Tuple

from claude_code_statusline import OLD_NAME, __version__, render, session
from claude_code_statusline.agents import agents_summary
from claude_code_statusline.config import adopt_old_folder, config_path, load_config, save_config
from claude_code_statusline.pricing import load_prices
from claude_code_statusline.stats import read_summary, run_git, summarize, write_summary

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
PROJECTS_DIR = CLAUDE_DIR / "projects"
SETTINGS = CLAUDE_DIR / "settings.json"
LIVE_DIR = CLAUDE_DIR / "sessions"  # what each running Claude Code is doing, in a file named after its process
# the cache of versions before 0.2.0 was in a folder of another name: adopt_old_folder moves it here where it is first
# used, which is drawing the status line, a refresh, and uninstall
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "claude-code-statusline"

SUMMARY_MAX_AGE = 300   # seconds; usage, week and burn lines
BURN_RETRY = 60         # seconds; how soon the summary is counted again while it has no burn rate for the 5h window
AGENTS_MAX_AGE = 5      # seconds; agents line
# seconds; install has Claude Code also run the status line this often, not only on its messages: the least it allows,
# so that the working mark turns. A run takes about 0.08 s
REFRESH_INTERVAL = 1
OLD_REFRESH_INTERVALS = (10, 2)  # what earlier versions' install added: an upgrade moves them to REFRESH_INTERVAL
BASE_TIMEOUT = 5        # seconds for the status line you had before
STALE_LOCK = 120        # seconds; an older refresh lock was left by a crashed run
SESSION_SYNC_LIMIT = 1 << 20  # bytes of new transcript read while rendering; more is read in the background
GIT_TIMEOUT = 1         # seconds for git status; a slow one still leaves the branch shown
KEEP_DAYS = 30          # days the cache keeps the state of a session nobody looks at
NESTED_ENV = "CLAUDE_CODE_STATUSLINE_NESTED"  # set for the status line you had before: ours in it prints nothing
LIMITS = ("five_hour", "seven_day")  # Claude's usage limits the context line shows


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="claude-code-statusline",
        description="A Claude Code status line: model, branch, context, limits, tools, agents, todos, lines changed, "
                    "commits, tokens and cost, today and over months.",
        epilog="Without a command it renders the status line from the session JSON on stdin (Claude Code does this).",
    )
    parser.add_argument("--version", action="version", version=f"claude-code-statusline {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("install", help="use claude-code-statusline as Claude Code's status line "
                                   "(uninstall puts yours back)")
    sub.add_parser("uninstall", help="restore the status line you had before")
    sub.add_parser("refresh", help="recompute usage, cost and commits now")
    agents = sub.add_parser("refresh-agents", help=argparse.SUPPRESS)
    agents.add_argument("transcript")
    sessions = sub.add_parser("refresh-session", help=argparse.SUPPRESS)
    sessions.add_argument("transcript")
    args = parser.parse_args(argv)

    if args.command == "install":
        return install()
    if args.command == "uninstall":
        return uninstall()
    if args.command == "refresh":
        return locked("summary", refresh_summary)
    if args.command == "refresh-agents":
        return locked(f"agents-{Path(args.transcript).stem}", lambda: refresh_agents(Path(args.transcript)))
    if args.command == "refresh-session":
        return locked(f"session-{Path(args.transcript).stem}", lambda: refresh_session(Path(args.transcript)))
    return render_statusline(sys.stdin.read() if not sys.stdin.isatty() else "{}")


# --- rendering (runs on every status line update, must be fast) ---

def render_statusline(raw: str) -> int:
    if os.environ.get(NESTED_ENV):
        return 0  # we run inside the status line shown above ours; the outer one prints our lines once
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    cfg = load_config()
    show = cfg["lines"]
    now = time.time()
    lines: List[str] = []

    def add(line: Optional[str]) -> None:
        if line:
            lines.append(line)

    base = cfg.get("base_command")
    if base:
        add(run_base(base, raw))

    adopt_old_folder(CACHE_DIR)
    # before the refresh starts, which takes the 5-hour window from the cache; also with the bars off: the burn line
    limits = known_limits(data.get("rate_limits"), now)
    summary = read_summary(CACHE_DIR / "summary.json")
    if summary is None or now - summary.get("generated", 0) > summary_max_age(summary, limits):
        spawn("refresh")

    workspace = data.get("workspace") or {}
    cwd = workspace.get("current_dir") or data.get("cwd") or ""
    cost = data.get("cost") or {}
    window = data.get("context_window") or {}
    transcript = Path(data["transcript_path"]) if data.get("transcript_path") else None
    state = session_info(transcript) if transcript and any(show[k] for k in ("session", "tools", "todos", "work")) else None

    project = os.path.basename((workspace.get("project_dir") or cwd).rstrip("/"))
    turn = state["turn"] if state else None
    activity = ({"busy": "working", "waiting": "needs you", "idle": "waiting"}.get(live_status(data.get("session_id")))
                or ("working" if turn and turn["busy"] else "waiting" if turn else ""))
    busy = activity in ("working", "needs you")
    if show["session"]:
        branch, dirty = git_status(cwd)
        duration = cost.get("total_duration_ms")
        name = data.get("session_name")  # the name you gave it, else the one Claude made up
        title = name if isinstance(name, str) and name else state["title"] if state else ""
        effort = (data.get("effort") or {}).get("level")
        add(render.session_line((data.get("model") or {}).get("display_name") or "", project, branch, dirty,
                                title, duration / 1000 if duration is not None else None,
                                cost.get("total_cost_usd"), cfg.get("issue_url", ""),
                                effort=effort if isinstance(effort, str) else "",
                                turn_effort=state["now"]["effort"] if busy else "",
                                fast=data.get("fast_mode") is True,
                                thinking=(data.get("thinking") or {}).get("enabled") is not False))
    if show["context"]:
        add(render.context_line(context_percent(window), limits.get("five_hour"), limits.get("seven_day"), now))
    # the subagents' summary also has the files they changed, for the work line
    found = cached_agents(transcript) if (show["agents"] or show["work"]) and transcript else None
    agents = found if show["agents"] else None
    # the working mark turns while Claude works, and the subagents' while one runs, also when the session waits
    turning = activity == "working" or bool(agents and agents.get("running"))
    frame = next_frame(transcript.stem, now) if transcript and turning else 0
    if show["tools"] and state:
        happened = state["now"]
        spent = prompt_cost(transcript.stem, turn["start"] if turn else None, cost.get("total_cost_usd"))
        before = [render.turn_text(turn, spent, now, activity, frame, session.speed(state)),
                  render.needs_you_text(activity),
                  render.waiting_text(turn, data.get("prompt_cache"), now) if activity == "waiting" else None,
                  render.skill_text(happened["skill"]) if busy else None]
        after = [render.failure_text(happened["failed"]), render.denied_text(happened["denied"]),
                 render.alarms_text(happened)]
        add(render.tools_line(state["running"], state["counts"], now, state["errors"], before, after, line_width()))
    if agents:
        add(render.agents_line(agents, frame, line_width()))
    if show["todos"] and state:
        add(render.todos_line(state["todos"]))
    # the project's numbers over all its sessions; the work line takes its commits today from them
    mine = (summary.get("projects") or {}).get(transcript.parent.name) if summary and transcript else None
    if show["work"]:
        files = {}
        for changed in (state["files"] if state else {}), (found or {}).get("files") or {}:
            for path, counts in changed.items():
                session.changed(files, path, counts)
        added, removed, count = project_changes(files, workspace.get("project_dir") or cwd)
        add(render.work_line(added, removed, (mine or {}).get("commits_today"), state["tokens"] if state else None,
                             count, data.get("pr")))
    # under the session's own lines, the project's and then those of all projects, each under a line that names it,
    # the numbers set in from the title as a list
    sections = [(f"Project {project}", [render.INDENT + render.project_line(mine)] if show["project"] and mine else []),
                ("All projects", [render.INDENT + line for name, draw in (("usage", render.usage_line),
                                                                          ("week", render.week_line),
                                                                          ("burn", render.burn_line))
                                  if summary and show["all_projects"] and show[name]
                                  for line in [draw(summary)] if line])]
    rows = "\n".join(lines + [line for _, part in sections for line in part]).split("\n")
    width = min(max(map(render.visible_len, rows)), line_width() or 1000)
    gap = bool(lines)  # a blank row between the session's lines and the numbers of many sessions
    for title, part in sections:
        if part:
            lines += [render.GAP] * gap + [render.rule(width, title)] + part
            gap = False

    print("\n".join(lines))
    return 0


def context_percent(window: dict) -> Optional[float]:
    """How full the context window is: Claude Code's own number, else from the tokens of the last request. Before the
    first request Claude Code sends the window's size and no usage: that is 0 %, not a line left out."""
    if window.get("used_percentage") is not None:
        return float(window["used_percentage"])
    usage, size = window.get("current_usage") or {}, window.get("context_window_size")
    if not size:
        return None
    used = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return 100.0 * used / size


def live_status(session_id) -> Optional[str]:
    """What Claude Code says the session is doing: busy (Claude works), waiting (it needs you: a permission prompt, a
    question, a dialog) or idle (it waits for your next prompt). It keeps that in a file of its process, which it names
    to the status line in CLAUDE_PID; None when it does not."""
    pid = os.environ.get("CLAUDE_PID", "")
    data = read_json(LIVE_DIR / f"{pid}.json") if pid.isdigit() and session_id else None
    if data and data.get("sessionId") == session_id and data.get("status") in ("busy", "waiting", "idle"):
        return data["status"]
    return None


def next_frame(key: str, now: float) -> int:
    """The working mark's next step: one each update, so that it turns evenly however the updates fall in time, also
    when they come between two ticks of the clock. Counted by the clock while the cache cannot keep it."""
    path = CACHE_DIR / "sessions" / f"{key}.spin.json"
    last = (read_json(path) or {}).get("frame")
    frame = (last + 1 if isinstance(last, int) else int(now)) % len(render.SPINNER)
    write_json(path, {"frame": frame})
    return frame


def prompt_cost(key: str, start: Optional[float], total) -> Optional[float]:
    """What the current prompt has cost so far: the session's cost now, less what it had cost before the prompt. That
    is the last cost seen before it, as the first update after a prompt can already include its first answer."""
    if not isinstance(total, (int, float)):
        return None
    path = CACHE_DIR / "sessions" / f"{key}.cost.json"
    saved = read_json(path) or {}
    base = saved.get("base")
    if saved.get("start") != start:  # a new prompt
        base = saved.get("cost")
    if not isinstance(base, (int, float)) or base > total:  # unknown, or the cost began anew
        base = None
    mine = {"start": start, "base": base, "cost": total}
    if saved != mine:
        write_json(path, mine)
    return total - base if start is not None and base is not None else None


def line_width() -> Optional[int]:
    """The room on a row: Claude Code gives the terminal's width, and cuts a wider row with "…". It advises leaving
    a few columns spare."""
    try:
        columns = int(os.environ.get("COLUMNS", ""))
    except ValueError:
        return None
    return columns - 4 if columns > 20 else None


def summary_max_age(summary: dict, limits: dict) -> int:
    """How old summary.json may get. While the 5-hour limit's window runs and the summary has no burn rate for it,
    counted in the window before or too early in this one, a minute, so the burn line is not gone for 5 minutes."""
    window_ends = (limits.get("five_hour") or {}).get("resets_at")
    burn = summary.get("burn") or {}
    return BURN_RETRY if window_ends and burn.get("ends") != window_ends else SUMMARY_MAX_AGE


def known_limits(given: Optional[dict], now: float) -> dict:
    """Claude's 5-hour and weekly limits. Claude Code learns them from the API's answers: a new session has none before
    its first request, and an idle one keeps the numbers of its last. The limits are the account's, the same in every
    session, so the cache keeps the newest any session has seen, and each session shows those."""
    path = CACHE_DIR / "limits" / "rate_limits.json"
    given = given if isinstance(given, dict) else {}
    saved = read_json(path) or {}
    best = {}
    for name in LIMITS:
        limit = newest(given.get(name), saved.get(name))
        if limit:
            best[name] = limit
    if best != {name: saved[name] for name in LIMITS if name in saved}:
        write_json(path, best)
    return {name: {"used_percentage": 0} if ended(limit, now) else limit for name, limit in best.items()}


def newest(*limits) -> Optional[dict]:
    """The latest numbers of one limit: those of the later window, else the higher, as use within a window only grows."""
    valid = [x for x in limits if isinstance(x, dict) and isinstance(x.get("used_percentage"), (int, float))
             and isinstance(x.get("resets_at") or 0, (int, float))]
    return max(valid, key=lambda x: (x.get("resets_at") or 0, x["used_percentage"])) if valid else None


def ended(limit: dict, now: float) -> bool:
    """The limit's window has reset since: nothing is used in the new one until a request."""
    return limit.get("resets_at") is not None and limit["resets_at"] <= now


def run_base(command: str, raw: str) -> str:
    try:
        r = subprocess.run(["bash", "-c", command], input=raw, capture_output=True, text=True, timeout=BASE_TIMEOUT,
                           env={**os.environ, NESTED_ENV: "1"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.rstrip("\n")


def git_status(cwd: str) -> Tuple[str, bool]:
    """The branch checked out in cwd, and whether it has changes not yet committed, from `git status`. The branch
    alone comes from HEAD when that is too slow (a huge tree, a network drive), or when the repository's own config
    names filters: git status would run them to compare files. Submodules are not looked inside, for the same reason:
    each has a config of its own."""
    if not cwd or not os.path.isdir(cwd):
        return "", False
    try:
        r = None if has_own_filters(cwd) else run_git(
            cwd, "--no-optional-locks", "status", "--porcelain=v2", "--branch", "--ignore-submodules=dirty",
            timeout=GIT_TIMEOUT)
    except OSError:
        return "", False
    except subprocess.TimeoutExpired:
        r = None
    if r is None or r.returncode != 0:
        try:
            head = run_git(cwd, "symbolic-ref", "--quiet", "--short", "HEAD", timeout=GIT_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired):
            return "", False
        return (head.stdout.strip() if head.returncode == 0 else ""), False
    branch, dirty = "", False
    for line in r.stdout.splitlines():
        if line.startswith("# branch.head "):
            head = line[len("# branch.head "):]
            branch = "" if head == "(detached)" else head
        elif line and not line.startswith("#"):
            dirty = True
    return branch, dirty


def project_changes(files: dict, folder: str) -> Tuple[int, int, int]:
    """The lines added and removed, and the files, of the changes inside the project's git repository (inside its
    folder, when it is not in one) that git does not ignore. What Claude and its agents write elsewhere for their own
    work, as scripts in a scratchpad, is not a change to the project."""
    if not folder or not files:
        return 0, 0, 0
    root = repo_root(folder)
    inside: dict = {}
    for path, lines in files.items():
        real = os.path.realpath(os.path.join(folder, path))  # a path given relative is relative to the project
        if os.path.commonpath([root, real]) == root:
            session.changed(inside, real, lines)
    if inside and os.path.exists(os.path.join(root, ".git")):
        for path in git_ignored(root, list(inside)):
            inside.pop(path, None)
    return sum(a for a, _ in inside.values()), sum(r for _, r in inside.values()), len(inside)


def repo_root(folder: str) -> str:
    """The top of the git repository that holds folder: the nearest folder up with a .git (a folder, or a file in a
    worktree or submodule). The folder itself when none has."""
    start = top = os.path.realpath(folder)
    while not os.path.exists(os.path.join(top, ".git")):
        if os.path.dirname(top) == top:
            return start
        top = os.path.dirname(top)
    return top


def git_ignored(root: str, paths: List[str]) -> set:
    """Those of the paths, all inside the repository at root, that git ignores; none when git cannot tell. A file git
    tracks is never ignored. check-ignore only reads the ignore files and the index: it runs no program."""
    try:
        r = run_git(root, "check-ignore", "-z", "--stdin", timeout=GIT_TIMEOUT, stdin="\0".join(paths) + "\0")
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {os.path.realpath(os.path.join(root, p)) for p in r.stdout.split("\0") if p} if r.returncode == 0 else set()


def has_own_filters(cwd: str) -> bool:
    """Whether the repository's config, rather than your own, names a program to filter files through (git-crypt,
    nbstripout, or anything a .git from a download asks for), or cannot be read to tell (--show-scope is git 2.26)."""
    r = run_git(cwd, "config", "--show-scope", "--get-regexp", r"^filter\..+\.(clean|process)$", timeout=GIT_TIMEOUT)
    return r.returncode not in (0, 1) or any(line.split("\t", 1)[0] in ("local", "worktree")
                                             for line in r.stdout.splitlines())


def read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_json(path: Path, data: dict) -> None:
    """Into a folder of the cache, and only while the cache exists: only a refresh creates it, uninstall removes it."""
    try:
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
    except OSError:
        pass


def session_info(transcript: Path) -> dict:
    """What the session is doing: the state kept from the previous update, plus what the transcript gained since.
    A big gain, as on the first update of a long session, is read in the background instead."""
    path = CACHE_DIR / "sessions" / f"{transcript.stem}.json"
    state = read_json(path)
    if not state or state.get("version") != session.STATE_VERSION:
        state = session.new_state()
    try:
        size = transcript.stat().st_size
    except OSError:
        return state
    offset = state["offset"] if size >= state["offset"] else 0
    if size == offset:
        return state
    if size - offset > SESSION_SYNC_LIMIT:
        spawn("refresh-session", str(transcript))
        return state
    state = session.read(transcript, transcript.stem, state)
    write_json(path, state)
    return state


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
    """Run a refresh in the background, detached from the status line process. It runs in the folder that holds the
    package: python -m puts its working folder first on sys.path, and the status line runs in the session's project,
    where a json.py from a download would otherwise be imported and run."""
    try:
        subprocess.Popen([sys.executable, "-m", "claude_code_statusline", *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         cwd=str(Path(__file__).resolve().parents[1]))
    except OSError:
        pass


# --- background refreshes ---

def locked(name: str, fn) -> int:
    """Run fn unless another process is already doing the same refresh. Only here is the cache folder created: the
    writers do not create it, so a refresh that outlives an uninstall cannot bring the cache back."""
    lock = CACHE_DIR / f".{name}.lock"
    adopt_old_folder(CACHE_DIR)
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
    """Remove the cache folder, also one that still has the old name. It is renamed away first, in one step, so that a
    refresh writing at that moment finds no folder instead of keeping the removal from finishing."""
    adopt_old_folder(CACHE_DIR)
    gone = CACHE_DIR.with_name(f".{CACHE_DIR.name}-removed-{os.getpid()}")
    try:
        CACHE_DIR.rename(gone)
    except FileNotFoundError:
        return
    except OSError:
        gone = CACHE_DIR  # cannot rename it: remove it where it is
    shutil.rmtree(gone, ignore_errors=True)


def refresh_summary() -> None:
    prune(CACHE_DIR / "sessions", CACHE_DIR / "agents")
    cfg = load_config()
    five_hour = (read_json(CACHE_DIR / "limits" / "rate_limits.json") or {}).get("five_hour") or {}
    summary = summarize(PROJECTS_DIR, CACHE_DIR, load_prices(CACHE_DIR), repo_dirs=cfg.get("repo_dirs"),
                        limit_resets=five_hour.get("resets_at"))
    write_summary(CACHE_DIR / "summary.json", summary)


def refresh_session(transcript: Path) -> None:
    path = CACHE_DIR / "sessions" / f"{transcript.stem}.json"
    write_json(path, session.read(transcript, transcript.stem, read_json(path)))


def prune(*folders: Path) -> None:
    """Drop what the cache keeps for sessions nobody has looked at for a while."""
    cutoff = time.time() - KEEP_DAYS * 86400
    for folder in folders:
        for path in folder.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass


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
    return shutil.which("claude-code-statusline") or str(Path(sys.argv[0]).absolute())


def is_ours(command: str) -> bool:
    """Whether a status line command runs claude-code-statusline itself, or cc-statusline, its name before 0.2.0, by
    any path or by its bare name, also with VAR=value words, or env, exec, command or nohup, in front of it."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    while words and (words[0] in ("env", "exec", "command", "nohup") or words[0].startswith("-")
                     or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", words[0])):
        words = words[1:]
    return bool(words) and os.path.basename(os.path.expanduser(words[0])) in ("claude-code-statusline", OLD_NAME)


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


def count_usage_first_time() -> None:
    """Count the history before install ends, not in the background: until summary.json exists the status line draws
    without the usage, week and burn lines and without the commits, and the first prompt after installing would show
    it that way. The install is done by now, so a failure is reported but does not fail it: the background tries
    again."""
    print("Counting your Claude usage for the first time (this can take a few seconds)…", flush=True)
    try:
        locked("summary", refresh_summary)
    except Exception as e:
        print(f"Could not count your usage now ({type(e).__name__}: {e}); the background will try again.",
              file=sys.stderr)
        spawn("refresh")


def install() -> int:
    loaded = load_settings_and_config()
    if loaded is None:
        return 1
    settings, cfg = loaded
    me = own_command()
    status_line = status_line_of(settings)
    current = status_line.get("command") or ""
    if "previous_command" not in cfg and cfg.get("base_command") and not is_ours(cfg["base_command"]):
        # 0.1.0 kept the status line you had as base_command and showed it above ours
        cfg["previous_command"] = cfg.pop("base_command")
        print(f"Your earlier status line is no longer shown above ours; uninstall puts it back: "
              f"{short(cfg['previous_command'])}")
    if current and not is_ours(current):  # the status line you have now comes back with uninstall
        if cfg.get("previous_command") != current:
            print(f"Your current status line is kept for claude-code-statusline uninstall to put back: "
                  f"{short(current)}")
        cfg["previous_command"] = current
    if not is_ours(current):
        cfg.pop("refresh_interval_added", None)  # the flag is about an earlier install; an interval here is its own
    for key in ("previous_command", "base_command"):
        if is_ours(cfg.get(key) or ""):
            del cfg[key]  # it would run claude-code-statusline inside itself, or put it back after an uninstall
    cfg.setdefault("previous_command", "")  # also marks the config as written by this version
    if cfg.get("base_command"):
        print(f"Shown above our lines: {short(cfg['base_command'])} (remove base_command from {config_path()} "
              "to hide it)")
    installed = {**status_line, "type": "command", "command": me}  # keeps keys such as padding and refreshInterval
    if "refreshInterval" not in installed:
        installed["refreshInterval"] = REFRESH_INTERVAL
        cfg["refresh_interval_added"] = True  # uninstall takes out an interval that install added, and no other
    elif cfg.get("refresh_interval_added") and installed["refreshInterval"] in OLD_REFRESH_INTERVALS:
        installed["refreshInterval"] = REFRESH_INTERVAL  # an earlier install's; an interval you set stays
    save_config(cfg)
    settings["statusLine"] = installed
    write_settings(settings)
    print(f"Claude Code now uses {me} as its status line. Settings: {config_path()}")
    adopt_old_folder(CACHE_DIR)  # numbers that an older version cached are not a first time
    if read_summary(CACHE_DIR / "summary.json") is None:
        count_usage_first_time()
    else:
        spawn("refresh")
    return 0


def uninstall() -> int:
    loaded = load_settings_and_config()
    if loaded is None:
        return 1
    settings, cfg = loaded
    status_line = status_line_of(settings)
    current = status_line.get("command") or ""
    # a config without previous_command was written by 0.1.0, which kept the status line you had as base_command
    previous = cfg.get("previous_command") if "previous_command" in cfg else cfg.get("base_command")
    previous = previous if previous and not is_ours(previous) else ""
    added_interval = cfg.pop("refresh_interval_added", None)  # set when install added the refreshInterval
    if is_ours(current):
        if previous:
            restored = {**status_line, "type": "command", "command": previous}
            if added_interval:
                restored.pop("refreshInterval", None)  # install added it: it was not part of the status line you had
            settings["statusLine"] = restored
            print(f"Restored your previous status line: {short(previous)}")
        else:
            settings.pop("statusLine", None)
            print("Removed the status line from Claude Code settings.")
        write_settings(settings)
    elif current:
        print(f"Claude Code's status line is not claude-code-statusline, so it stays as it is: {short(current)}")
    if added_interval is not None:
        save_config(cfg)  # the flag goes: the status line it told about is no longer ours
    remove_cache()  # a refresh still running cannot write it back: see locked()
    return 0
