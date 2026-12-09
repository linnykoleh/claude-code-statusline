"""Turn the numbers into status line text. Numbers are as dim as their labels, but for the session's time and cost on
the first line, in the terminal's own colour. Colour is for what to look at: running tools and agents yellow, lines
added green and removed red, and bars and percentages by how full they are."""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Dict, List, Optional

from claude_code_statusline.usage import parse_ts

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"
RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN = (f"\033[{n}m" for n in (31, 32, 33, 34, 35, 36))
# what a session does, marked and coloured as in Claude Code Sessions (ccs)
BRIGHT_GREEN, LIGHT_BLUE, PINK = "\033[38;5;41m", "\033[38;5;75m", "\033[1;38;5;213m"
SPINNER = "◐◓◑◒"  # the working mark turns a quarter each update
# an empty-looking row: Claude Code drops empty rows and rows of spaces, but not this blank Braille pattern
GAP = "\u2800"
INDENT = GAP + " "  # numbers under a section's title stand in by two columns; Claude Code trims leading spaces
SEP = f"{DIM} │ {RESET}"
BAR_CELLS = 14  # about 7 % each
RUNNING_TOOL_SECONDS = 15 * 60  # a tool that started earlier and never got its result is not shown as running
TITLE_LEN = 29  # the first line is the widest: a longer session name would push the time and cost off a 17" screen
DENIALS = {"automode-blocked": "auto-blocked", "user-rejected": "rejected", "permission-rule": "blocked by rule"}
REVIEW = {"approved": GREEN, "changes_requested": RED}  # pending and draft stay dim

ISSUE_KEY = re.compile(r"([A-Z][A-Z0-9]+-\d+)")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
STYLING = re.compile(r"\x1b\]8;;[^\x1b]*\x1b\\|\x1b\[[0-9;]*m")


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


def visible_len(text: str) -> int:
    return len(STYLING.sub("", text))


def fit(parts: List[Optional[str]], width: Optional[int]) -> Optional[str]:
    """The parts joined, less as many from the end as do not fit the width: Claude Code would cut the row in the
    middle of one. So the parts come most important first."""
    parts = [p for p in parts if p]
    while width and len(parts) > 1 and visible_len(SEP.join(parts)) > width:
        parts.pop()
    return SEP.join(parts) if parts else None


def bar(fraction: float, color: str) -> str:
    """Whole cells only: a cell filled in part (▌) leaves a gap before the track. Any use at all fills a cell, so a
    usage limit shows from its first percent."""
    full = max(0, min(BAR_CELLS, round(fraction * BAR_CELLS)))
    if fraction > 0 and not full:
        full = 1
    return (c(color, "█" * full) if full else "") + (dim("░" * (BAR_CELLS - full)) if full < BAR_CELLS else "")


def context_color(percent: float) -> str:
    """Since Claude Code 2.1.336 the percentage is of the room before it compacts the conversation, or of the whole
    window when auto-compact is off: red is the last fifth of it."""
    return GREEN if percent < 50 else YELLOW if percent < 80 else RED


def limit_color(percent: float) -> str:
    return BLUE if percent < 70 else YELLOW if percent < 90 else RED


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


def model_tag(model: str, effort: str = "", turn_effort: str = "", fast: bool = False, thinking: bool = True) -> str:
    """[Opus 5.5 xhigh]: the model and its effort, in the model's colour, and fast mode or thinking turned off when so.
    An effort a skill or ultrathink raised for the turn shows instead of the session's, in yellow: max·turn."""
    extras = []
    if turn_effort and turn_effort != effort:
        extras.append(c(YELLOW, f"{printable(turn_effort)}·turn"))
    elif effort:
        extras.append(c(CYAN, printable(effort)))
    if fast:
        extras.append(c(YELLOW, "fast"))
    if not thinking:
        extras.append(dim("no think"))
    if not extras:
        return c(CYAN, f"[{printable(model)}]")
    return f"{c(CYAN, '[' + printable(model))} {' '.join(extras)}{c(CYAN, ']')}"


def session_line(model: str, project: str, branch: str, dirty: bool, title: str, duration: Optional[float],
                 cost: Optional[float], issue_url: str = "", effort: str = "",
                 turn_effort: str = "", fast: bool = False, thinking: bool = True) -> Optional[str]:
    parts: List[str] = []
    if model:
        parts.append(model_tag(model, effort, turn_effort, fast, thinking))
    where = " ".join(p for p in (c(YELLOW, printable(project)) if project else "",
                                  branch_text(branch, dirty, issue_url) if branch else "") if p)
    if where:
        parts.append(where)
    if title:
        parts.append(clip(title, TITLE_LEN))
    if duration is not None:
        parts.append(f"{dim('⏱')} {fmt_duration(duration, days=False)}")
    if cost is not None:
        parts.append(f"${cost:.2f}")  # with cents: a session costs dollars, not thousands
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


def tools_line(running: Dict[str, dict], counts: Dict[str, int], now: float, errors: Optional[Dict[str, int]] = None,
               before: List[Optional[str]] = (), after: List[Optional[str]] = (),
               width: Optional[int] = None) -> Optional[str]:
    """What the session does: what comes before (the prompt's turn, the skill), the (at most two) tools
    running now, what comes after (what went wrong), then the four tools used most, with how many of their calls
    failed. Whatever does not fit the width goes, from the end."""
    def recent(t: dict) -> bool:
        start = parse_ts(t.get("start"))
        return start is not None and now - start < RUNNING_TOOL_SECONDS

    errors = errors or {}
    active = sorted((t for t in running.values() if recent(t)), key=lambda t: parse_ts(t["start"]))[-2:]
    doing = [f"{c(YELLOW, '◐')} {c(CYAN, tool_name(t['name']))}"
             + (dim(f": {printable(t['target'])}") if t.get("target") else "") for t in active]
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    done = [f"{c(GREEN, '✓')} {c(CYAN, tool_name(name))} {dim(f'×{n}')}"
            + (f" {dim(f'({errors[name]}')}{c(RED, '✗')}{dim(')')}" if errors.get(name) else "") for name, n in top]
    return fit([*before, *doing, *after, *done], width)


def turn_text(turn: Optional[dict], cost: Optional[float], now: float, activity: str,
              frame: int = 0, speed: Optional[float] = None) -> Optional[str]:
    """What the session does, with the prompt it is about: how long the prompt took, what it cost and how fast its
    last answer was written. Marked as in Claude Code Sessions: green and turning while Claude works
    (◐ #12 1m 12s · $0.42 · out 42 tok/s), pink while it needs you (◉ #12 2m 5s · $0.42), blue when it waits for your
    next prompt (○ #12 52s · $0.31)."""
    if activity == "working":
        mark = c(BRIGHT_GREEN, SPINNER[frame % len(SPINNER)])
    elif activity == "needs you":
        mark = c(PINK, "◉")
    elif activity == "waiting" and turn:
        mark = c(LIGHT_BLUE, "○")
    else:
        return None
    if not turn:
        return mark
    took = turn.get("took") if activity == "waiting" else now - turn["start"]
    text = f"#{turn['n']}" + (f" {fmt_duration(took, seconds=True)}" if took is not None else "")
    if cost is not None:
        text += f" · {fmt_usd(cost)}"
    if speed:
        text += f" · out {speed:.0f} tok/s"
    return f"{mark} {dim(text)}"


def needs_you_text(activity: str) -> Optional[str]:
    """Claude waits for your answer: a permission prompt, a question, a dialog."""
    return c(PINK, "needs you") if activity == "needs you" else None


def waiting_text(turn: Optional[dict], cache, now: float) -> Optional[str]:
    """While Claude waits for your next prompt: since when, and how long the prompt cache stays warm. A prompt after
    it went cold writes the whole conversation to the cache again."""
    parts = []
    if turn and turn.get("end"):
        parts.append(dim(f"idle {fmt_duration(now - turn['end'])}"))
    if isinstance(cache, dict):
        expires = cache.get("expires_at")
        expires = expires if isinstance(expires, (int, float)) else None
        if cache.get("warm") is True and expires and expires > now:
            parts.append(c(YELLOW if expires - now < 60 else DIM, f"cache {fmt_duration(expires - now)}"))
        elif cache.get("warm") is False or (expires and expires <= now):
            cold = c(YELLOW, "cache cold")
            recache = cache.get("recache_tokens_if_cold")
            if isinstance(recache, (int, float)) and recache > 0:
                cold += dim(f", next prompt +{fmt_tokens(recache)} tok")
            parts.append(cold)
    return dim(" · ").join(parts) if parts else None


def skill_text(skill: str) -> Optional[str]:
    """The skill at work in the turn, by its own name: superpowers:test-driven-development is test-driven-development.
    No mark: the skill is loaded, not running."""
    return f"{dim('skill')} {c(CYAN, clip(skill.rsplit(':', 1)[-1], 30))}" if skill else None


def failure_text(failed: Optional[dict]) -> Optional[str]:
    """The last tool call that failed in the turn."""
    if not failed:
        return None
    return f"{c(RED, '✗')} {c(CYAN, tool_name(failed['name']))}" + (
        dim(f": {printable(failed['target'])}") if failed.get("target") else "")


def denied_text(denied: Dict[str, int]) -> Optional[str]:
    """Tool calls refused in the turn: by the auto mode's classifier, by you, by a permission rule."""
    if not denied:
        return None
    return f"{c(YELLOW, '⊘')} " + dim(" · ".join(f"{n} {DENIALS.get(kind, printable(kind))}"
                                                for kind, n in sorted(denied.items())))


def alarms_text(now_state: dict) -> Optional[str]:
    """What else went wrong in the turn: API errors, failing hooks, MCP servers that dropped."""
    parts = []
    api = now_state.get("api")
    if api:
        parts.append(f"API {printable(api['status'])}" + (f" ×{api['n']}" if api["n"] > 1 else ""))
    if now_state.get("hooks"):
        parts.append("hook ✗ " + ", ".join(printable(h) for h in now_state["hooks"]))
    if now_state.get("mcp"):
        parts.append("MCP ✗ " + ", ".join(printable(m) for m in now_state["mcp"]))
    return f"{c(YELLOW, '⚠')} {dim(' · '.join(parts))}" if parts else None


def tool_name(name: str) -> str:
    """An MCP tool by its own name: mcp__claude_ai_Jira__jira_search is jira_search."""
    return printable(name.rsplit("__", 1)[-1] if name.startswith("mcp__") else name)


def agents_line(a: dict, frame: int = 0, width: Optional[int] = None) -> str:
    """The subagents: how many run and of which types, marked yellow and turning as the session's working mark does,
    how many are done, what they all spent, and the types of all of them. Claude Code lists each running one under the
    prompt, with what it does and for how long, so none is named here. What does not fit the width goes from the
    types at the end, so that what they spent stays."""
    status = dim(f"{a['done']} done")
    if a.get("running"):
        kinds = a.get("running_types") or []
        running = f"{a['running']} running"
        head = f"{c(YELLOW, SPINNER[frame % len(SPINNER)])} {c(YELLOW, running)}"
        if kinds:
            head += f"{dim(':')} {type_list(kinds, 2)}"
        status = f"{head} {dim('·')} {status}"
    parts = [status, dim(f"{fmt_tokens(a['tokens'])} tok · {fmt_usd(a['cost'])}")]
    types = a.get("types") or []
    for shown in range(len(types), 0, -1):
        line = f"{dim('Agents:')} {SEP.join(parts + [type_list(types, shown)])}"
        if not width or visible_len(line) <= width:
            return line
    return f"{dim('Agents:')} {SEP.join(parts)}"


def type_list(types: List[list], shown: int) -> str:
    """Agent types with how many of each (none for one), the first few, and how many types more: Explore ×3, Plan +2
    is Explore three times, Plan once and two other types."""
    names = dim(", ").join(c(BLUE, printable(name)) + (f" {dim(f'×{n}')}" if n > 1 else "") for name, n in types[:shown])
    more = len(types) - shown
    return names + (f" {dim(f'+{more}')}" if more > 0 else "")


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


def work_line(added: int, removed: int, commits_today: Optional[int], tokens: Optional[List[int]], files: int = 0,
              pr: Optional[dict] = None) -> str:
    """Lines Claude and its agents changed in the project in this session and in how many files, your commits in the
    project today, the branch's pull request, and the session's tokens."""
    changed = f"{c(GREEN, f'+{added}')} {c(RED, f'−{removed}')}"
    if files:
        changed += dim(f" in {files} file{'' if files == 1 else 's'}")
    parts = [changed]
    if commits_today is not None:
        noun = "commit" if commits_today == 1 else "commits"
        parts.append(dim(f"{commits_today} {noun} today"))
    if pr_text(pr):
        parts.append(pr_text(pr))
    if tokens and any(tokens):
        given, out, written, read = tokens
        parts.append(dim(f"Tokens {fmt_tokens(given + out + written + read)} (in {fmt_tokens(given)} "
                         f"· out {fmt_tokens(out)} · cache {fmt_tokens(written + read)})"))
    return SEP.join(parts)


def pr_text(pr: Optional[dict]) -> Optional[str]:
    """PR #12 approved, or MR !56 for GitLab: a link to it, with its review state."""
    if not isinstance(pr, dict) or not isinstance(pr.get("number"), (int, str)) or not str(pr["number"]).isdigit():
        return None
    label = c(CYAN, f"MR !{pr['number']}" if pr.get("kind") == "mr" else f"PR #{pr['number']}")
    url = printable(pr.get("url") or "")
    text = link(url, label) if url.startswith(("https://", "http://")) else label
    state = pr.get("review_state")
    if isinstance(state, str) and state:
        text += " " + c(REVIEW.get(state, DIM), printable(state.replace("_", " ")))
    return text


def rule(width: int, title: str = "") -> str:
    """A dim line across the status line that starts with the name of what comes under it, "All projects ─────": the
    name in the terminal's own colour, as the session's time and cost, so that the parts stand out."""
    head = f"{clip(title, max(1, width - 2))} " if title else ""
    return head + dim("─" * max(1, width - len(head)))


def project_line(p: dict) -> str:
    """The project over all its sessions: 2.0B tok · $868 · 15 sessions · 14h 20m with Claude · 34 commits · since
    2 Dec. Its transcripts go back to that day: Claude Code deletes older ones."""
    def counted(n: int, noun: str) -> str:
        return f"{n} {noun}{'' if n == 1 else 's'}"

    parts = [f"{fmt_tokens(p['tokens'])} tok", fmt_usd(p["cost"]), counted(p["sessions"], "session")]
    if p.get("worked"):
        parts.append(f"{fmt_duration(p['worked'], days=False)} with Claude")
    if p.get("commits") is not None:
        parts.append(counted(p["commits"], "commit"))
    since = date.fromisoformat(p["since"])
    parts.append(f"since {since.day} {since.strftime('%b')}")
    return dim(" · ".join(parts))


def usage_line(s: dict) -> str:
    def period(label: str, p: dict) -> str:
        return f"{label} {fmt_tokens(p['tokens'])} tok · {fmt_usd(p['cost'])}"

    today = period("Today", s["today"])
    cost, avg = s["today"]["cost"], s.get("avg_day_cost")
    if cost is not None and avg:
        today += f" ({int(cost / avg * 10) / 10:g}× avg)"
    periods = [today, period("Last 30 days", s["last_30_days"]), period("Last 6 months", s["last_6_months"])]
    return dim("  │  ".join(periods))


def week_line(s: dict) -> str:
    commits = s["commits_week"]
    return dim(f"This week: {commits['commits']} commits · {commits['repos']} repos · {fmt_usd(s['week']['cost'])}")


def burn_line(s: dict) -> Optional[str]:
    b = s.get("burn")
    if not b or b["ends"] <= time.time():
        return None
    ends = time.strftime("%H:%M", time.localtime(b["ends"]))
    return dim(f"Burn {fmt_usd(b['per_hour'])}/h → ~{fmt_usd(b['projected'])} by {ends}")
