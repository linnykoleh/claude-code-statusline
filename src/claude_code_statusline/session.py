"""What the current session is doing, from its transcript: the tools it runs and has run, its todo list, the name it
got with /rename, the tokens it used, and how fast its last response was written.

A transcript only grows, so it is read from where the previous read stopped; the state of each session is kept in the
cache folder.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from claude_code_statusline.usage import parse_ts, tokens_of

STATE_VERSION = 3
CHUNK = 4 << 20  # bytes read at a time
SEEN_KEEP = 64  # recent responses remembered across reads: one response is often logged in several records
TARGET_LEN = 40
SPEED_FRESH = 120  # seconds after its last response that a session's output speed is still shown
CREATED = re.compile(r"^Task #(\S+) created successfully")
# shown on the agents and todos lines instead
NOT_TOOLS = {"Task", "Agent", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList"}


def new_state() -> dict:
    return {"version": STATE_VERSION, "offset": 0, "running": {}, "counts": {}, "todos": [], "task_ids": {},
            "creating": {}, "title": "", "tokens": [0, 0, 0, 0], "seen": [], "prev_ts": None, "last": None}


def read(transcript: Path, session_id: str, state: Optional[dict] = None) -> dict:
    """The state after reading what the transcript gained since state["offset"]; all of it without a state.
    A last record that is still being written is left for the next read."""
    state = state if state and state.get("version") == STATE_VERSION else new_state()
    try:
        size = transcript.stat().st_size
    except OSError:
        return state
    if size < state["offset"]:  # rewritten: read it again
        state = new_state()
    try:
        with transcript.open("rb") as f:
            f.seek(state["offset"])
            pos, rest = state["offset"], b""
            while pos + len(rest) < size:
                chunk = f.read(min(CHUNK, size - pos - len(rest)))
                if not chunk:
                    break
                data = rest + chunk  # starts at pos
                end = data.rfind(b"\n")
                if end < 0:
                    rest = data
                    continue
                for line in data[:end].split(b"\n"):
                    apply(state, line, session_id)
                pos, rest = pos + end + 1, data[end + 1:]
    except OSError:
        pass  # keep what was read: the offset below matches the records already applied
    state["offset"] = pos
    return state


def speed(state: dict, now: float) -> Optional[float]:
    """Output tokens per second of the session's last response, while it is recent: its tokens over the time from
    the record before it (the prompt or a tool result) to its last record."""
    last = state.get("last")
    if not last or last.get("start") is None or now - last["end"] > SPEED_FRESH:
        return None
    took = last["end"] - last["start"]
    return last["out"] / took if took >= 1 else None


def apply(state: dict, line: bytes, session_id: str) -> None:
    try:
        rec = json.loads(line)
    except ValueError:
        return
    if not isinstance(rec, dict) or rec.get("sessionId") not in (None, session_id):
        return  # a resumed or forked session can carry records copied from the session it came from
    try:
        kind = rec.get("type")
        if kind == "custom-title" and isinstance(rec.get("customTitle"), str):
            state["title"] = rec["customTitle"]
        elif kind == "assistant":
            assistant(state, rec)
        elif kind == "user":
            user(state, rec)
    except Exception:  # a record of a shape we do not know is skipped; the status line must keep working
        return
    finally:
        # a response starts when its request is sent (an api-request record, in newer Claude Code) or, before that,
        # with the prompt or tool result it answers; records such as attachments are written while it is under way
        ts = parse_ts(rec.get("timestamp")) if isinstance(rec.get("timestamp"), str) else None
        if ts is not None and rec.get("type") in ("user", "api-request"):
            state["prev_ts"] = ts


def assistant(state: dict, rec: dict) -> None:
    msg = rec.get("message") or {}
    usage = msg.get("usage")
    key = f"{msg.get('id')}/{rec.get('requestId')}"
    if isinstance(usage, dict):
        if key not in state["seen"]:
            state["seen"] = (state["seen"] + [key])[-SEEN_KEEP:]
            i, o, w, w1h, r = tokens_of(usage)
            t = state["tokens"]
            t[0], t[1], t[2], t[3] = t[0] + i, t[1] + o, t[2] + w + w1h, t[3] + r
        timed(state, key, parse_ts(rec.get("timestamp")), usage.get("output_tokens") or 0)
    content = msg.get("content")
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            tool_use(state, block, rec.get("timestamp"))


def timed(state: dict, key: str, ts: Optional[float], out: int) -> None:
    """Remember when the latest response started (the record before its first one) and ended (its last record)."""
    if ts is None:
        return
    last = state["last"]
    if last and last["key"] == key:
        last["end"], last["out"] = ts, out
    else:
        state["last"] = {"key": key, "start": state["prev_ts"], "end": ts, "out": out}


def tool_use(state: dict, block: dict, ts: Optional[str]) -> None:
    name, inp, tool_id = block.get("name") or "", block.get("input"), block.get("id")
    inp = inp if isinstance(inp, dict) else {}
    if name == "TodoWrite":
        state["todos"] = [{"content": t.get("content") or "", "status": t.get("status") or "pending",
                           "active": t.get("activeForm") or ""}
                          for t in inp.get("todos") or [] if isinstance(t, dict)]
        state["task_ids"] = {}
    elif name == "TaskCreate":
        # Claude Code gives the task its number in the result: "Task #4 created successfully: ..."
        state["todos"].append({"content": inp.get("subject") or inp.get("description") or "Untitled task",
                               "status": inp.get("status") or "pending", "active": inp.get("activeForm") or ""})
        state["creating"][tool_id] = len(state["todos"]) - 1
    elif name == "TaskUpdate":
        i = task_index(state, inp.get("taskId"))
        if i is not None:
            todo = state["todos"][i]
            todo["status"] = inp.get("status") or todo["status"]
            todo["content"] = inp.get("subject") or todo["content"]
            todo["active"] = inp.get("activeForm") or todo["active"]
    elif name not in NOT_TOOLS and tool_id:
        state["running"][tool_id] = {"name": name, "target": target(name, inp), "start": ts}


def task_index(state: dict, task_id) -> Optional[int]:
    """The todo a TaskUpdate means: by the number Claude Code gave it, else, when no number is known, by its place
    (tasks count from 1)."""
    if task_id is None:
        return None
    if str(task_id) in state["task_ids"]:
        return state["task_ids"][str(task_id)]
    if state["task_ids"]:
        return None
    try:
        n = int(task_id)
    except (TypeError, ValueError):
        return None
    return n - 1 if 1 <= n <= len(state["todos"]) else None


def user(state: dict, rec: dict) -> None:
    content = (rec.get("message") or {}).get("content")
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            done = state["running"].pop(block.get("tool_use_id"), None)
            if done:
                state["counts"][done["name"]] = state["counts"].get(done["name"], 0) + 1
            created = state["creating"].pop(block.get("tool_use_id"), None)
            if created is not None:
                m = CREATED.match(result_text(block))
                if block.get("is_error"):
                    state["todos"][created]["status"] = "deleted"  # the task was not created
                elif m:
                    state["task_ids"][m.group(1)] = created


def result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        return "".join(c.get("text") or "" for c in content if isinstance(c, dict))
    return content if isinstance(content, str) else ""


def target(name: str, inp: dict) -> str:
    """What a tool works on, in a few words: a file name, a command, a pattern, a host."""
    if name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        text = os.path.basename(str(inp.get("file_path") or inp.get("notebook_path") or ""))
    elif name == "Bash":
        text = next(iter(str(inp.get("command") or "").strip().splitlines()), "")
    elif name in ("Grep", "Glob"):
        text = str(inp.get("pattern") or "")
    elif name == "WebFetch":
        text = str(inp.get("url") or "").split("://")[-1].split("/")[0]
    elif name == "WebSearch":
        text = str(inp.get("query") or "")
    else:
        text = ""
    return text if len(text) <= TARGET_LEN else text[:TARGET_LEN - 1] + "…"

