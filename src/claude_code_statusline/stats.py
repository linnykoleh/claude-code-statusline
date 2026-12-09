"""Numbers for the status line, computed in the background and cached in summary.json."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from claude_code_statusline.pricing import Prices
from claude_code_statusline.usage import Tokens, add_tokens, cost_of, daily_tokens, recent_responses, scan, total_tokens

BLOCK_SECONDS = 5 * 3600  # Claude usage limits reset in 5-hour windows
REPO_LOOKBACK_DAYS = 30   # repos where you ran Claude in this many days are checked for commits


def summarize(projects_dir: Path, cache_dir: Path, prices: Prices, now: Optional[float] = None,
              repo_dirs: Optional[List[str]] = None, limit_resets: Optional[float] = None) -> dict:
    """The numbers of all projects; limit_resets is when the 5-hour limit's window ends, if Claude Code told it."""
    now = time.time() if now is None else now
    files = scan(projects_dir, cache_dir, now)
    days = daily_tokens(files)
    today = date.fromtimestamp(now)

    def period(start: date) -> dict:
        tokens: Tokens = {}
        for day, t in days.items():
            if day >= start.isoformat():
                for model, counts in t.items():
                    add_tokens(tokens, model, counts)
        return {"tokens": total_tokens(tokens), "cost": cost_of(tokens, prices)}

    # average cost of the days you used Claude in the last 30 days, today excluded
    previous = [cost_of(t, prices) for day, t in days.items()
                if (today - timedelta(days=29)).isoformat() <= day < today.isoformat()]
    previous = [c for c in previous if c]
    monday = today - timedelta(days=today.weekday())

    repos = sorted(set(recent_repos(files, now)) | set(repos_under(repo_dirs or [])))
    return {
        "generated": now,
        "today": period(today),
        "avg_day_cost": sum(previous) / len(previous) if previous else None,
        "last_30_days": period(today - timedelta(days=29)),
        "last_6_months": period(months_ago(today, 6)),
        "week": period(monday),
        "burn": burn_rate(files, prices, now, limit_resets),
        "commits_week": count_commits(repos, datetime.combine(monday, datetime.min.time())),
        "projects": project_totals(files, projects_dir, prices, now),
    }


def project_totals(files: Dict[str, dict], projects_dir: Path, prices: Prices, now: float) -> Dict[str, dict]:
    """{project folder: its numbers} for the projects you worked in during the last 30 days, which is where a session
    can be open now: the tokens and cost of all its sessions and their subagents, how many sessions, how long Claude
    worked on their prompts, since when its transcripts go back, and your commits in its repository since then and
    since midnight."""
    midnight = datetime.combine(date.fromtimestamp(now), datetime.min.time())
    groups: Dict[str, List[Tuple[Path, dict]]] = {}
    for path, data in files.items():
        try:
            rel = Path(path).relative_to(projects_dir)
        except ValueError:
            continue
        groups.setdefault(rel.parts[0], []).append((rel, data))
    totals: Dict[str, dict] = {}
    for folder, entries in groups.items():
        if not any(d.get("last_ts") and now - d["last_ts"] < REPO_LOOKBACK_DAYS * 86400 for _, d in entries):
            continue
        tokens: Tokens = {}
        for _, d in entries:
            for t in d["days"].values():
                for model, counts in t.items():
                    add_tokens(tokens, model, counts)
        days = [day for _, d in entries for day in d["days"]]
        if not days:
            continue
        since = min(days)
        sessions = [d for rel, d in entries if len(rel.parts) == 2]  # the subagents' transcripts are deeper
        cwd = next((d["cwd"] for d in sessions if d.get("cwd") and os.path.isdir(d["cwd"])), "")
        top = (_git(cwd, "rev-parse", "--show-toplevel") or "").strip() if cwd else ""
        totals[folder] = {
            "tokens": total_tokens(tokens), "cost": cost_of(tokens, prices), "sessions": len(sessions),
            "worked": sum(d.get("worked") or 0 for _, d in entries), "since": since,
            "commits": count_commits([top], datetime.fromisoformat(since))["commits"] if top else None,
            "commits_today": count_commits([top], midnight)["commits"] if top else None,
        }
    return totals


def months_ago(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    m += 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    return date(y, m, 28)


def burn_rate(files: Dict[str, dict], prices: Prices, now: float, resets_at: Optional[float] = None) -> Optional[dict]:
    """Cost rate of the current 5-hour window and where it will end up when the window closes.

    The window is that of Claude's 5-hour limit, the 5h bar's: it ends at resets_at, which Claude Code reports, and
    began 5 hours before. Without the limit (no Pro or Max plan) the window is guessed as ccusage does.
    """
    block, end = ((recent_responses(files, resets_at - BLOCK_SECONDS), resets_at) if resets_at
                  else guessed_block(files, now))
    if not block or now >= end:
        return None
    tokens: Tokens = {}
    for _, model, counts in block:
        add_tokens(tokens, model, counts)
    cost = cost_of(tokens, prices)
    elapsed = block[-1][0] - block[0][0]
    if cost is None or elapsed < 60:
        return None
    per_hour = cost / elapsed * 3600
    return {"per_hour": per_hour, "projected": cost + per_hour * max(0.0, end - now) / 3600, "ends": end}


def guessed_block(files: Dict[str, dict], now: float) -> Tuple[list, float]:
    """The responses of the active 5-hour block and when it ends, as `ccusage blocks --active` finds them: a block
    starts at the full hour of its first response and lasts 5 hours; a new block starts when a response falls outside
    it or after 5 hours of silence."""
    start = last = None
    block: list = []
    for ts, model, counts in recent_responses(files, now - 2 * BLOCK_SECONDS):
        if start is None or ts >= start + BLOCK_SECONDS or ts - last >= BLOCK_SECONDS:
            start, block = ts - ts % 3600, []
        block.append((ts, model, counts))
        last = ts
    if not block or now - last >= BLOCK_SECONDS:
        return [], now
    return block, start + BLOCK_SECONDS


def recent_repos(files: Dict[str, dict], now: float) -> List[str]:
    """Git repositories you ran Claude in during the last 30 days."""
    dirs: Set[str] = {d["cwd"] for d in files.values()
                      if d.get("cwd") and d.get("last_ts") and now - d["last_ts"] < REPO_LOOKBACK_DAYS * 86400}
    repos: Set[str] = set()
    for d in dirs:
        if not os.path.isdir(d):
            continue
        top = _git(d, "rev-parse", "--show-toplevel")
        if top:
            repos.add(top.strip())
    return sorted(repos)


def repos_under(dirs: List[str], depth: int = 3) -> List[str]:
    """Git repositories inside the given folders (config "repo_dirs"), up to a few levels deep."""
    found: Set[str] = set()
    for d in dirs:
        root = Path(os.path.expanduser(d))
        if not root.is_dir():
            continue
        for level in range(depth):
            for git_dir in root.glob("/".join(["*"] * level + [".git"])):
                found.add(str(git_dir.parent))
    return sorted(found)


def count_commits(repos: List[str], since: datetime) -> dict:
    """Your commits since a moment, over the given repos; author = each repo's user.email."""
    total, active = 0, 0
    for repo in repos:
        email = (_git(repo, "config", "user.email") or "").strip()
        if not email:
            continue
        out = _git(repo, "log", "--all", f"--since={since.isoformat()}", f"--author={email}", "--format=%H") or ""
        n = len(set(out.split()))
        total += n
        active += n > 0
    return {"commits": total, "repos": active}


def run_git(cwd: str, *args: str, timeout: float = 10, stdin: Optional[str] = None) -> subprocess.CompletedProcess:
    """git in cwd, without the programs that the repository's own config can name: an fsmonitor hook (status), gpg
    to check signatures (log), a fetch of what a partial clone lacks, or a bare repository planted in a cloned tree.
    The status line runs git in folders unasked, and a .git that came with a download must not get its programs run."""
    return subprocess.run(["git", "-c", "core.fsmonitor=", "-c", "log.showSignature=false",
                           "-c", "safe.bareRepository=explicit", "-C", cwd, *args],
                          input=stdin, capture_output=True, text=True, timeout=timeout,
                          env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))


def _git(cwd: str, *args: str) -> Optional[str]:
    try:
        r = run_git(cwd, *args)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def write_summary(path: Path, summary: dict) -> None:
    tmp = path.with_suffix(".tmp")  # into the existing cache folder only: uninstall may have removed it
    tmp.write_text(json.dumps(summary))
    tmp.replace(path)


def read_summary(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None
