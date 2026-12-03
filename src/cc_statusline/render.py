"""Turn the numbers into status line text. Labels are dim; values are coloured by what they are: tokens cyan, money
yellow, commits magenta, agents and tools by their state, and bars and percentages by how full they are."""

from __future__ import annotations

import re
import time
from typing import Dict, List, Optional

from cc_statusline.usage import parse_ts

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"
RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN = (f"\033[{n}m" for n in (31, 32, 33, 34, 35, 36))
SEP = f"{DIM} │ {RESET}"
WIDE_SEP = f"{DIM}  │  {RESET}"
BAR_CELLS = 10
RUNNING_TOOL_SECONDS = 15 * 60  # a tool that started earlier and never got its result is not shown as running

ISSUE_KEY = re.compile(r"([A-Z][A-Z0-9]+-\d+)")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def c(color: str, text) -> str:
    return f"{color}{text}{RESET}"


def dim(text) -> str:
    return c(DIM, text)


def fmt_tokens(n: float) -> str:
    if n >= 1e9:
        return f"{int(n / 1e8) / 10:g}B"
    if n >= 1e7:
        return f"{int(n / 1e6)}M"
    if n >= 1e6:
        return f"{int(n / 1e5) / 10:g}M"
    if n >= 1e3:
        return f"{int(n / 1e3)}k"
    return f"{int(n)}"


def fmt_usd(x: Optional[float]) -> str:
    if x is None:
        return "$?"
    if x >= 1000:
        return f"${int(x / 100) / 10:g}k"
    if x >= 10:
        return f"${int(x)}"
    return f"${x:.2f}"


def fmt_duration(s: float, seconds: bool = False, days: bool = True) -> str:
    """45s, 14m (1m 12s with seconds), 2h 14m, 3d 4h (25h 27m without days)."""
    s = int(max(0, s))
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    if not days:
        d, h = 0, s // 3600
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s % 60}s" if seconds else f"{m}m"
    return f"{s}s"


def printable(text) -> str:
    """Text on one line, without control characters. Transcripts, folder names and branches can hold any character,
    and the terminal would run an escape sequence among them (set the clipboard, clear the screen) instead of showing
    it."""
    return " ".join(CONTROL.sub(" ", str(text)).split())


def clip(text: str, length: int) -> str:
    """Printable text at most this long: Claude Code cuts a status line row at the edge of the terminal, and what
    comes after a long text (a count, the time, the cost) would go with it."""
    text = printable(text)
    return text if len(text) <= length else text[:length - 1] + "…"


def tok(n: float) -> str:
    return c(CYAN, fmt_tokens(n))


def usd(x: Optional[float]) -> str:
    return c(YELLOW, fmt_usd(x))


def bar(fraction: float, color: str) -> str:
    full = max(0, min(BAR_CELLS, round(fraction * BAR_CELLS)))
    return (c(color, "█" * full) if full else "") + (dim("░" * (BAR_CELLS - full)) if full < BAR_CELLS else "")


def context_color(percent: float) -> str:  # Claude Code compacts the conversation at about 80 %
    return GREEN if percent < 50 else YELLOW if percent < 80 else RED


def limit_color(percent: float) -> str:
    return BLUE if percent < 70 else YELLOW if percent < 90 else RED


def ratio_color(ratio: float) -> str:
    return GREEN if ratio < 1 else YELLOW if ratio < 2 else RED


def link(url: str, text: str) -> str:
    """Clickable text in terminals that support OSC 8 hyperlinks; plain text elsewhere."""
    return f"\033]8;;{url}\033\\{text}\033]8;;\033\\"


def branch_text(branch: str, dirty: bool, issue_url: str = "") -> str:
    """git:(PAY-512-refund-retries*), with the issue key a link when issue_url is set."""
    branch = clip(branch, 40)
    m = ISSUE_KEY.search(branch)
    if m:
        key = c(BOLD + CYAN, m.group(1))
        if issue_url:
            key = link(issue_url.replace("{key}", m.group(1)), key)
        name = c(CYAN, branch[:m.start(1)]) + key + c(CYAN, branch[m.end(1):])
    else:
        name = c(CYAN, branch)
    return f"{c(MAGENTA, 'git:(')}{name}{c(YELLOW, '*') if dirty else ''}{c(MAGENTA, ')')}"


def session_line(model: str, project: str, branch: str, dirty: bool, title: str, duration: Optional[float],
                 cost: Optional[float], speed: Optional[float], issue_url: str = "") -> Optional[str]:
    parts: List[str] = []
    if model:
        parts.append(c(CYAN, f"[{printable(model)}]"))
    where = " ".join(p for p in (c(YELLOW, printable(project)) if project else "",
                                  branch_text(branch, dirty, issue_url) if branch else "") if p)
    if where:
        parts.append(where)
    if title:
        parts.append(clip(title, 30))
    if duration is not None:
        parts.append(f"{dim('⏱')} {fmt_duration(duration, days=False)}")
    if cost is not None:
        parts.append(c(YELLOW, f"${cost:.2f}"))  # with cents: a session costs dollars, not thousands
    if speed:
        parts.append(f"{dim('out')} {c(CYAN, f'{speed:.0f}')} {dim('tok/s')}")
    return SEP.join(parts) if parts else None


def context_line(percent: Optional[float], five_hour: Optional[dict], seven_day: Optional[dict],
                 now: float) -> Optional[str]:
    """How full the context window is, and Claude's 5-hour and weekly usage limits with when they reset."""
    parts: List[str] = []
    if percent is not None:
        col = context_color(percent)
        parts.append(f"{dim('Context')} {bar(percent / 100, col)} {c(col, f'{round(percent)}%')}")
    for label, limit in (("5h", five_hour), ("Week", seven_day)):
        if not limit or limit.get("used_percentage") is None:
            continue
        used = limit["used_percentage"]
        col = limit_color(used)
        text = f"{dim(label)} {bar(used / 100, col)} {c(col, f'{round(used)}%')}"
        if limit.get("resets_at"):
            text += " " + dim(f"(resets in {fmt_duration(limit['resets_at'] - now)})")
        parts.append(text)
    return SEP.join(parts) if parts else None


def tools_line(running: Dict[str, dict], counts: Dict[str, int], now: float) -> Optional[str]:
    """The (at most two) tools running now, then the four used most in the session."""
    def recent(t: dict) -> bool:
        start = parse_ts(t.get("start"))
        return start is not None and now - start < RUNNING_TOOL_SECONDS

    active = sorted((t for t in running.values() if recent(t)), key=lambda t: parse_ts(t["start"]))[-2:]
    parts = [f"{c(YELLOW, '◐')} {c(CYAN, tool_name(t['name']))}"
             + (dim(f": {printable(t['target'])}") if t.get("target") else "") for t in active]
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    parts += [f"{c(GREEN, '✓')} {c(CYAN, tool_name(name))} {dim(f'×{n}')}" for name, n in top]
    return SEP.join(parts) if parts else None


def tool_name(name: str) -> str:
    """An MCP tool by its own name: mcp__claude_ai_Jira__jira_search is jira_search."""
    return printable(name.rsplit("__", 1)[-1] if name.startswith("mcp__") else name)


def agents_line(a: dict, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    head: List[str] = []
    active = a.get("active") or []
    if active:
        first = active[0]
        what = f"{dim(':')} {clip(first['description'], 40)}" if first.get("description") else ""
        since = dim(f" ({fmt_duration(now - first['start'], seconds=True)})") if first.get("start") else ""
        head.append(f"{c(YELLOW, '◐')} {c(BLUE, printable(first.get('type') or 'agent'))}{what}{since}")
        if a["running"] > 1:
            head.append(c(YELLOW, f"+{a['running'] - 1} running"))
    elif a["running"]:
        head.append(c(YELLOW, f"{a['running']} running"))
    done = c(GREEN, f"{a['done']} done")
    status = f"{' '.join(head)} {dim('·')} {done}" if head else done
    types = dim(", ").join(f"{c(BLUE, printable(name))} {dim(f'×{n}')}" for name, n in a["types"])
    return f"{dim('Agents:')} {status}{SEP}{types}{SEP}{tok(a['tokens'])} {dim('tok ·')} {usd(a['cost'])}"


def todos_line(todos: List[dict]) -> Optional[str]:
    """The todo being worked on, else the next one, and how many are done. Deleted tasks do not count."""
    todos = [t for t in todos if t.get("status") != "deleted"]
    if not todos:
        return None
    done = sum(t.get("status") == "completed" for t in todos)
    progress = dim(f"({done}/{len(todos)})")
    if done == len(todos):
        return f"{c(GREEN, '✓')} All done {progress}"
    current = next((t for t in todos if t.get("status") == "in_progress"), None) \
        or next(t for t in todos if t.get("status") != "completed")
    return f"{c(YELLOW, '▸')} {clip(current.get('content') or '', 50)} {progress}"


def work_line(added: int, removed: int, commits_today: Optional[int], tokens: Optional[List[int]]) -> str:
    """Lines Claude changed in this session, your commits today, and the session's tokens."""
    parts = [f"{c(GREEN, f'+{added}')} {c(RED, f'−{removed}')}"]
    if commits_today is not None:
        noun = "commit" if commits_today == 1 else "commits"
        parts.append(f"{c(MAGENTA, commits_today)} {dim(noun + ' today')}")
    if tokens and any(tokens):
        given, out, written, read = tokens
        parts.append(f"{dim('Tokens')} {tok(given + out + written + read)} {dim('(in')} {tok(given)} "
                     f"{dim('· out')} {tok(out)} {dim('· cache')} {tok(written + read)}{dim(')')}")
    return SEP.join(parts)


def usage_line(s: dict) -> str:
    def period(label: str, p: dict) -> str:
        return f"{dim(label)} {tok(p['tokens'])} {dim('tok ·')} {usd(p['cost'])}"

    today = period("Today", s["today"])
    cost, avg = s["today"]["cost"], s.get("avg_day_cost")
    if cost is not None and avg:
        ratio = int(cost / avg * 10) / 10
        today += " " + c(ratio_color(ratio), f"({ratio:g}× avg)")
    return WIDE_SEP.join([today, period("Last 30 days", s["last_30_days"]), period("Last 6 months", s["last_6_months"])])


def week_line(s: dict) -> str:
    commits = s["commits_week"]
    return (f"{dim('This week:')} {c(MAGENTA, commits['commits'])} {dim('commits ·')} "
            f"{c(MAGENTA, commits['repos'])} {dim('repos ·')} {usd(s['week']['cost'])}")


def burn_line(s: dict) -> Optional[str]:
    b = s.get("burn")
    if not b or b["ends"] <= time.time():
        return None
    ends = time.strftime("%H:%M", time.localtime(b["ends"]))
    return (f"{dim('Burn')} {c(YELLOW, fmt_usd(b['per_hour']) + '/h')} {dim('→')} "
            f"{c(YELLOW, '~' + fmt_usd(b['projected']))} {dim(f'by {ends}')}")
