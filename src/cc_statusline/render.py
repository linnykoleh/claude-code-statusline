"""Turn the cached numbers into status line text."""

from __future__ import annotations

import re
import time
from typing import List, Optional

DIM, RESET = "\033[2m", "\033[0m"
GREEN, RED, CYAN, YELLOW = "\033[32m", "\033[31m", "\033[36m", "\033[33m"
SEP = f"{DIM} │ {RESET}"
WIDE_SEP = f"{DIM}  │  {RESET}"

ISSUE_KEY = re.compile(r"([A-Z][A-Z0-9]+-\d+)")


def fmt_tokens(n: float) -> str:
    if n >= 1e9:
        return f"{int(n / 1e8) / 10:g}B"
    if n >= 1e7:
        return f"{int(n / 1e6)}M"
    if n >= 1e6:
        return f"{int(n / 1e5) / 10:g}M"
    return f"{int(n / 1e3)}k"


def fmt_usd(x: Optional[float]) -> str:
    if x is None:
        return "$?"
    if x >= 1000:
        return f"${int(x / 100) / 10:g}k"
    if x >= 10:
        return f"${int(x)}"
    return f"${x:.2f}"


def dim(text: str) -> str:
    return f"{DIM}{text}{RESET}"


def link(url: str, text: str) -> str:
    """Clickable text in terminals that support OSC 8 hyperlinks; plain text elsewhere."""
    return f"\033]8;;{url}\033\\{text}\033]8;;\033\\"


def work_line(branch: str, added: int, removed: int, commits_today: Optional[int], issue_url: str = "") -> str:
    parts: List[str] = []
    m = ISSUE_KEY.search(branch or "")
    if m:
        key = f"{CYAN}{m.group(1)}{RESET}"
        parts.append(link(issue_url.replace("{key}", m.group(1)), key) if issue_url else key)
    parts.append(f"{GREEN}+{added}{RESET} {RED}−{removed}{RESET}")
    if commits_today is not None:
        parts.append(dim(f"{commits_today} commit{'s' if commits_today != 1 else ''} today"))
    return SEP.join(parts)


def agents_line(a: dict) -> str:
    status = f"{a['done']} done"
    if a["running"]:
        status = f"{RESET}{YELLOW}{a['running']} running{RESET}{DIM} · {status}"
    types = ", ".join(f"{name} ×{n}" for name, n in a["types"])
    return dim(f"Agents: {status} │ {types} │ {fmt_tokens(a['tokens'])} tok · {fmt_usd(a['cost'])}")


def usage_line(s: dict) -> str:
    def period(label: str, p: dict) -> str:
        return f"{label} {fmt_tokens(p['tokens'])} tok · {fmt_usd(p['cost'])}"

    today = period("Today", s["today"])
    cost, avg = s["today"]["cost"], s.get("avg_day_cost")
    if cost is not None and avg:
        today += f" ({int(cost / avg * 10) / 10:g}× avg)"
    return dim("  │  ".join([today, period("Last 30 days", s["last_30_days"]), period("Last 6 months", s["last_6_months"])]))


def week_line(s: dict) -> str:
    c = s["commits_week"]
    return dim(f"This week: {c['commits']} commits · {c['repos']} repos · {fmt_usd(s['week']['cost'])}")


def burn_line(s: dict) -> Optional[str]:
    b = s.get("burn")
    if not b or b["ends"] <= time.time():
        return None
    ends = time.strftime("%H:%M", time.localtime(b["ends"]))
    return dim(f"Burn {fmt_usd(b['per_hour'])}/h → ~{fmt_usd(b['projected'])} by {ends}")
