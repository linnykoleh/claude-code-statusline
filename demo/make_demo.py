"""Draw the README picture: the real claude-code-statusline on made-up data, so nothing of yours ends up in it.

    python demo/make_demo.py            # writes demo/statusline.png; needs Google Chrome or Chromium

It builds a throwaway Claude Code folder (a session with tools, todos and subagents, and six months of history) and
three git repositories with commits, runs claude-code-statusline from this checkout on them, and photographs its
coloured output in headless Chrome.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SID = "5f0c2d1e-7a4b-4c3d-9e8f-1a2b3c4d5e6f"
MODEL = "claude-opus-5-5"
# made-up prices per token, in the shape of the price table claude-code-statusline downloads
PRICES = {MODEL: {"input": 5e-6, "output": 2.5e-5, "cache_write": 6.25e-6, "cache_write_1h": 1e-5,
                  "cache_read": 5e-7}}
REPOS = ("payments-api", "billing-service", "web-app")
CHROME = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
          "google-chrome", "google-chrome-stable", "chromium", "chromium-browser")

# the terminal: One Dark colours, as in the claude-code-sessions demo
PALETTE = {31: "#e06c75", 32: "#98c379", 33: "#e5c07b", 34: "#61afef", 35: "#c678dd", 36: "#56b6c2",
           # of the 256 colours (38;5;N, kept here as 1000 + N): the marks of what the session does
           1041: "#00d75f", 1075: "#5fafff", 1213: "#ff87ff",
           1246: "#949494"}  # Claude Code's own list of agents
BG, FG = "#1e1f29", "#d6d6d6"


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "statusline.png"
    chrome = find_chrome()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        now = time.time()
        stdin, env = build(root, now)
        run(["refresh"], env)
        run(["refresh-agents", stdin["transcript_path"]], env)
        lines = run([], env, json.dumps(stdin)).rstrip("\n").split("\n")
        lines += agent_rows(lines)
        page = root / "statusline.html"
        page.write_text(to_page(lines))
        screenshot(chrome, page, out, "\n".join(lines))
    print(f"{out} ({out.stat().st_size // 1024} KB)")


# --- the made-up world ---

def build(root: Path, now: float):
    claude, code = root / "claude", root / "code"
    env = {**os.environ, "HOME": str(root / "home"), "CLAUDE_CONFIG_DIR": str(claude), "XDG_CACHE_HOME": str(root / "cache"),
           "XDG_CONFIG_HOME": str(root / "config"), "CLAUDE_CODE_STATUSLINE_CONFIG": str(root / "config.json"),
           "CLAUDE_CODE_STATUSLINE_OFFLINE": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "PYTHONPATH": str(ROOT / "src"), "COLUMNS": "124"}
    (root / "home").mkdir()
    (root / "config.json").write_text(json.dumps({"issue_url": "https://tracker.example.com/browse/{key}"}))
    cache = root / "cache" / "claude-code-statusline"
    cache.mkdir(parents=True)
    (cache / "prices-v2.json").write_text(json.dumps(PRICES))
    # the session had cost $11.98 when the prompt it works on was sent
    (cache / "sessions").mkdir()
    (cache / "sessions" / f"{SID}.cost.json").write_text(json.dumps({"start": prompt_time(now), "base": 11.98,
                                                                       "cost": 12.40}))

    for name in REPOS:
        make_repo(code / name, now, env)
    history(claude / "projects", code, now)
    transcript = session(claude / "projects" / project_dir(code / REPOS[0]), code / REPOS[0], now)
    subagents(transcript, now)
    repo = str(code / REPOS[0])
    stdin = {
        "model": {"id": MODEL, "display_name": "Opus 5.5"}, "session_id": SID, "transcript_path": str(transcript),
        "effort": {"level": "xhigh"}, "thinking": {"enabled": True},
        "pr": {"number": 128, "url": "https://github.com/example/payments-api/pull/128", "review_state": "approved"},
        "cwd": repo, "workspace": {"current_dir": repo, "project_dir": repo},
        "cost": {"total_cost_usd": 12.40, "total_duration_ms": (2 * 3600 + 14 * 60) * 1000},
        "context_window": {"context_window_size": 200_000, "used_percentage": 61, "total_output_tokens": 420},
        "rate_limits": {"five_hour": {"used_percentage": 28, "resets_at": now + 2 * 3600 + 45 * 60 + 30},
                        "seven_day": {"used_percentage": 38, "resets_at": now + 3 * 86400 + 4 * 3600 + 30}},
    }
    return stdin, env


def make_repo(repo: Path, now: float, env: dict) -> None:
    repo.mkdir(parents=True)
    branch = "PAY-512-refund-retries" if repo.name == REPOS[0] else "main"
    git(repo, env, "init", "-q", "-b", branch)
    git(repo, env, "config", "user.email", "dev@example.com")
    git(repo, env, "config", "user.name", "Dev")
    today = datetime.combine(date.fromtimestamp(now), datetime.min.time())
    earlier = today - timedelta(days=1) if today.weekday() > 0 else today  # still this week
    times = ([earlier + timedelta(hours=h) for h in (10, 14)] + [datetime.fromtimestamp(now - h * 3600) for h in (3, 2, 1)]
             if repo.name == REPOS[0] else [earlier + timedelta(hours=h) for h in (11, 16)])
    for i, when in enumerate(times):
        (repo / "notes.txt").write_text(f"change {i}\n")
        git(repo, {**env, "GIT_AUTHOR_DATE": when.isoformat(), "GIT_COMMITTER_DATE": when.isoformat()},
            "commit", "-q", "-a" if i else "--allow-empty", "-m", f"Change {i}", *(["--quiet"] if i else []))
        if i == 0:
            git(repo, env, "add", "notes.txt")
            git(repo, env, "commit", "-q", "--amend", "--no-edit")
    if repo.name == REPOS[0]:
        (repo / "refund.py").write_text("MAX_RETRIES = 3\n")  # not committed yet: the branch shows a *


def git(repo: Path, env: dict, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True)


def project_dir(repo: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(repo))


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def response(n: int, ts: float, session_id: str, cwd: Path, usage: dict) -> dict:
    return {"type": "assistant", "sessionId": session_id, "timestamp": iso(ts), "cwd": str(cwd),
            "requestId": f"req-{session_id[:8]}-{n}",
            "message": {"id": f"msg-{session_id[:8]}-{n}", "model": MODEL, "usage": usage, "content": []}}


def write_jsonl(path: Path, records) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def history(projects: Path, code: Path, now: float) -> None:
    """Six months of sessions on weekdays, a few on weekends, spread over the three repositories."""
    usage = {"input_tokens": 6, "output_tokens": 1300, "cache_creation_input_tokens": 1800,
             "cache_creation": {"ephemeral_1h_input_tokens": 1800}, "cache_read_input_tokens": 52_000}
    today = date.fromtimestamp(now)
    for back in range(1, 183):
        day = today - timedelta(days=back)
        responses = (260 + (back * 37) % 300) if day.weekday() < 5 else (back * 13) % 60
        if not responses:
            continue
        repo = code / REPOS[back % len(REPOS)]
        start = datetime.combine(day, datetime.min.time()).timestamp() + 9 * 3600
        sid = f"{back:08d}-0000-4000-8000-000000000000"
        write_jsonl(projects / project_dir(repo) / f"{sid}.jsonl",
                    [response(i, start + i * 60, sid, repo, usage) for i in range(responses)])
    # earlier today, in another session
    sid = "00000000-0000-4000-8000-0000000000aa"
    start = datetime.combine(today, datetime.min.time()).timestamp() + 8 * 3600
    write_jsonl(projects / project_dir(code / REPOS[1]) / f"{sid}.jsonl",
                [response(i, min(start + i * 40, now - 3 * 3600), sid, code / REPOS[1], usage) for i in range(330)])


def prompt_time(now: float) -> float:
    return float(int(now) - 72)  # whole seconds: the cost file names the prompt by its time


def session(folder: Path, repo: Path, now: float) -> Path:
    """The session the status line belongs to: named, with finished and running tools, a todo list, and its twelfth
    prompt under way, in which a test run failed."""
    usage = {"input_tokens": 80, "output_tokens": 1400, "cache_creation_input_tokens": 1300,
             "cache_creation": {"ephemeral_1h_input_tokens": 1300}, "cache_read_input_tokens": 10_000}
    start = now - (2 * 3600 + 14 * 60)
    records = [{"type": "custom-title", "customTitle": "Refund retries", "sessionId": SID},
               # the first prompt, which Claude worked on for 1h 48m
               {"type": "user", "sessionId": SID, "timestamp": iso(start), "origin": {"kind": "human"},
                "message": {"role": "user", "content": "Find why refunds are paid twice"}},
               {"type": "system", "subtype": "turn_duration", "durationMs": 6_480_000, "sessionId": SID,
                "timestamp": iso(start + 6480)}]
    records += [response(i, start + i * 52, SID, repo, usage) for i in range(150)]

    def use(tool_id, name, ago, **inp):
        return {"type": "assistant", "sessionId": SID, "timestamp": iso(now - ago), "cwd": str(repo),
                "message": {"id": f"tool-{tool_id}", "content": [{"type": "tool_use", "id": tool_id, "name": name,
                                                                   "input": inp}]}}

    def result(tool_id, ago, error=False):
        return {"type": "user", "sessionId": SID, "timestamp": iso(now - ago), "cwd": str(repo),
                "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "is_error": error}]}}

    done = ([("Read", {"file_path": f"{repo}/{f}"}) for f in ("refund.py", "retry.py", "api.py", "models.py",
                                                               "tests/test_refund.py", "README.md")]
            + [("Bash", {"command": c}) for c in ("git status", "pytest -q", "git diff", "pytest tests -q")]
            + [("Grep", {"pattern": p}) for p in ("retry", "refund_id")]
            # +97 −37 in the two files: each edit replaces old lines with new ones
            + [("Edit", {"file_path": f"{repo}/{f}", "old_string": "\n".join(f"old {i}" for i in range(old)),
                         "new_string": "\n".join(f"new {i}" for i in range(new))})
               for f, old, new in (("retry.py", 20, 60), ("api.py", 17, 37))])
    for i, (name, inp) in enumerate(done):
        records += [use(f"d{i}", name, 900 - i * 55, **inp), result(f"d{i}", 890 - i * 55)]
    started = prompt_time(now)
    records.append({"type": "user", "sessionId": SID, "timestamp": iso(started), "cwd": str(repo),
                    "promptId": "p12", "origin": {"kind": "human"}, "turnPosition": {"promptIndex": 12, "turnIndex": 14},
                    "message": {"role": "user", "content": "Cap the refund retries at five"}})
    records += [use("f1", "Bash", 50, command="npm test"), result("f1", 48, error=True)]
    # the last response: 420 tokens written in the 10 seconds after a tool result
    records += [result("d0", 45), dict(response(999, now - 35, SID, repo, dict(usage, output_tokens=420)))]
    todos = [("Reproduce the double refund", "completed"), ("Write a failing test", "completed"),
             ("Add the retry limit", "in_progress"), ("Make refunds idempotent", "pending"),
             ("Update the docs", "pending")]
    records.append(use("todo", "TodoWrite", 60, todos=[{"content": c, "status": s, "activeForm": c} for c, s in todos]))
    records.append(use("r1", "Edit", 20, file_path=f"{repo}/refund.py", old_string="3", new_string="5"))
    records.append(use("r2", "Bash", 4, command="pytest tests/test_refund.py -q"))
    return write_jsonl(folder / f"{SID}.jsonl", records)


def subagents(transcript: Path, now: float) -> None:
    usage = {"input_tokens": 40, "output_tokens": 9000, "cache_creation_input_tokens": 30_000,
             "cache_creation": {"ephemeral_1h_input_tokens": 30_000}, "cache_read_input_tokens": 320_000}
    folder = transcript.with_suffix("") / "subagents"
    agents = [("a1", "Explore", "Finding the retry code", None, 72), ("a2", "Explore", "Listing the refund paths", None, 58),
              ("a3", "Explore", "Reading the payment tests", True, 1500), ("a4", "Plan", "Planning the retry limit", None, 125),
              ("a5", "Plan", "Planning idempotent refunds", True, 700)]
    for name, kind, what, finished, ago in agents:
        meta = {"agentType": kind, "description": what} | ({"finished": True} if finished else {})
        (folder).mkdir(parents=True, exist_ok=True)
        (folder / f"agent-{name}.meta.json").write_text(json.dumps(meta))
        write_jsonl(folder / f"agent-{name}.jsonl", [response(i, now - ago + i * 20, SID, Path("/"), usage) for i in range(1)])


# the running agents as Claude Code lists them under the prompt with the agent-rows mod (mod/): its progress summary,
# how its tokens grew, how full its context is, what it cost, how long it has run, its tokens
AGENT_ROWS = [("Explore", "Reading refund.py for the retry loop", "▂▃▅▇█▆▄▅", 31, "$0.42", "1m 12s", "62k"),
              ("Explore", "Grepping the refund handlers", "▁▂▂▄▃▅▆▄", 24, "$0.31", "58s", "48k"),
              ("Plan", "Weighing a cap of three retries", "▄▅▆▅▃▄▅▆", 57, "$0.66", "2m 5s", "114k")]


SPINNER_FRAMES = "◐◓◑"  # each running agent's yellow mark, caught as it turns


def agent_rows(lines) -> list:
    """Claude Code's list of agents under the status line: its own `main` row, then a row for each running agent, each
    behind Claude Code's bullet and drawn as the mod draws it, with its turning mark, right-aligned to the status
    line's width. Written out
    here: the mod runs inside Claude Code, not in this script."""
    width = max(len(SGR.sub("", OSC8.sub("", line))) for line in lines)
    grey, reset = "\x1b[38;5;246m", "\x1b[0m"
    rows = ["", f"\x1b[1m⏺ main{reset}"]
    for (kind, label, spark, ctx, cost, took, tokens), mark in zip(AGENT_ROWS, SPINNER_FRAMES):
        ctx_color = "\x1b[31m" if ctx >= 80 else "\x1b[33m" if ctx >= 50 else "\x1b[2m"
        right = f"{spark} · ctx {ctx}% · {cost} · {took} · ↓ {tokens}"
        pad = width - 2 - len(f"{mark} {kind}  {label}") - len(right)
        rows.append(f"{grey}◯ {reset}\x1b[33m{mark}{reset} \x1b[34m{kind}{reset}{grey}  {label}{' ' * pad}{reset}"
                    f"\x1b[2m{spark} · ctx{reset} {ctx_color}{ctx}%{reset}\x1b[2m · {cost} · {took} · ↓ {tokens}{reset}")
    return rows


# --- running claude-code-statusline and photographing it ---

def run(args, env: dict, stdin: str = "") -> str:
    r = subprocess.run([sys.executable, "-m", "claude_code_statusline", *args], input=stdin, env=env,
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise SystemExit(f"claude-code-statusline {' '.join(args)} failed:\n{r.stderr}")
    return r.stdout


SGR = re.compile(r"\x1b\[([0-9;]*)m")
OSC8 = re.compile(r"\x1b\]8;;[^\x1b]*\x1b\\")


def to_html(line: str) -> str:
    out, fg, bold, dim, pos = [], None, False, False, 0
    line = OSC8.sub("", line)

    def span(text: str) -> str:
        if not text:
            return ""
        style = [f"color:{PALETTE.get(fg, FG)}"] + (["font-weight:700"] if bold else []) + (["opacity:.55"] if dim else [])
        return f'<span style="{";".join(style)}">{html.escape(text)}</span>'

    for m in SGR.finditer(line):
        out.append(span(line[pos:m.start()]))
        pos = m.end()
        codes = [int(x) for x in (m.group(1) or "0").split(";") if x]
        if codes[-3:-1] == [38, 5]:
            codes = codes[:-3] + [1000 + codes[-1]]
        for code in codes:
            if code == 0:
                fg, bold, dim = None, False, False
            elif code == 1:
                bold = True
            elif code == 2:
                dim = True
            else:
                fg = code
    out.append(span(line[pos:]))
    return "".join(out)


def to_page(lines) -> str:
    rows = "\n".join(to_html(line) for line in lines)
    return f"""<!doctype html><meta charset="utf-8"><style>
html,body{{margin:0;background:transparent}}
.w{{margin:14px;background:{BG};border-radius:10px;box-shadow:0 0 0 1px #2c2e3a,0 8px 24px rgba(0,0,0,.35);overflow:hidden}}
.b{{height:30px;background:#262835;display:flex;align-items:center;gap:8px;padding:0 14px}}
.b i{{width:12px;height:12px;border-radius:50%;display:inline-block}}
pre{{margin:0;padding:14px 18px 16px;font:15px/1.55 Menlo,Monaco,"DejaVu Sans Mono",monospace;color:{FG}}}
</style><div class="w"><div class="b"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i>
<i style="background:#28c840"></i></div><pre>{rows}</pre></div>"""


def find_chrome() -> str:
    """Google Chrome or Chromium: $CHROME, else the usual places."""
    for name in (os.environ.get("CHROME"),) + CHROME:
        if name and (shutil.which(name) or Path(name).exists()):
            return name
    raise SystemExit("Google Chrome or Chromium is needed to take the picture (or set CHROME to its path)")


def screenshot(chrome: str, page: Path, out: Path, text: str) -> None:
    lines = text.rstrip("\n").split("\n")
    widest = max(len(SGR.sub("", OSC8.sub("", line))) for line in lines)
    width, height = int(widest * 9.1) + 70, int(len(lines) * 23.3) + 92
    r = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                        "--default-background-color=00000000", f"--window-size={width},{height}",
                        f"--screenshot={out}", page.as_uri()], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise SystemExit(f"{chrome} could not take the picture:\n{r.stderr}")


if __name__ == "__main__":
    main()
