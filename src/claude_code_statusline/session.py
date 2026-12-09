"""What the current session is doing, from its transcript: the tools it runs and has run, its todo list, the name it
got with /rename, the tokens it used, how fast its last response was written, the files it changed and the lines it
added and removed in each, and the prompt it works on: since when, and what went wrong in it.

A transcript only grows, so it is read from where the previous read stopped; the state of each session is kept in the
cache folder.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from pathlib import Path
from typing import List, Optional

from claude_code_statusline.usage import parse_ts, tokens_of

STATE_VERSION = 5
CHUNK = 4 << 20  # bytes read at a time
SEEN_KEEP = 64  # recent responses remembered across reads: one response is often logged in several records
TARGET_LEN = 40
FILES_KEEP = 1000  # files changed that a session remembers; past that new files are not counted
CREATED = re.compile(r"^Task #(\S+) created successfully")
# shown on the agents and todos lines instead
NOT_TOOLS = {"Task", "Agent", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList"}
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
INTERRUPTED = "[Request interrupted by user"
NOT_PROMPTS = ("<command-", "<local-command-", "<task-notification", "<system-reminder", INTERRUPTED)


def new_state() -> dict:
    return {"version": STATE_VERSION, "offset": 0, "running": {}, "counts": {}, "todos": [], "task_ids": {},
            "creating": {}, "title": "", "tokens": [0, 0, 0, 0], "seen": [], "prev_ts": None, "last": None,
            "turn": None, "errors": {}, "files": {}, "mcp_ok": [], "now": new_turn()}


def new_turn() -> dict:
    """What went on while Claude worked on the latest prompt, kept until the next one: the last tool that failed, the
    tool calls that were refused by kind, API errors, failing hooks, MCP servers that dropped, the skill at work and
    the effort the turn ran at."""
    return {"failed": None, "denied": {}, "api": None, "hooks": [], "mcp": [], "skill": "", "effort": ""}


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


def speed(state: dict) -> Optional[float]:
    """Output tokens per second of the last response to the current prompt: its tokens over the time from the record
    before it (the prompt or a tool result) to its last record."""
    last = state.get("last")
    if not last or last.get("start") is None:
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
        elif kind == "system":
            system(state, rec)
        elif kind == "attachment" and isinstance(rec.get("attachment"), dict):
            attachment(state, rec["attachment"])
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
    now = state["now"]
    if rec.get("isApiErrorMessage"):
        status = rec.get("apiErrorStatus") or rec.get("error") or "error"
        now["api"] = {"n": (now["api"] or {}).get("n", 0) + 1, "status": str(status)}
    for field, name in (("perTurnEffort", "effort"), ("attributionSkill", "skill")):
        if isinstance(rec.get(field), str) and rec[field]:
            now[name] = rec[field]
    stop = msg.get("stop_reason")
    if stop == "end_turn":
        end_turn(state, parse_ts(rec.get("timestamp")))
    elif stop == "tool_use" and state["turn"]:
        state["turn"]["busy"] = True  # still at work, also on a turn whose start was not recognised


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
        path = inp.get("file_path") or inp.get("notebook_path")
        if name in EDIT_TOOLS and isinstance(path, str) and path:
            state["running"][tool_id].update(file=path, lines=edit_lines(name, inp))
        if name == "Skill" and isinstance(inp.get("skill"), str):
            state["now"]["skill"] = inp["skill"]


def edit_lines(name: str, inp: dict) -> List[int]:
    """The lines an edit adds and removes, judged from what it was asked to write: the transcripts of subagents carry
    no patch. A Write counts all its lines as added, for what it replaced, if anything, is not known."""
    if name == "Write":
        return [len(text(inp.get("content")).splitlines()), 0]
    if name == "NotebookEdit":
        return [0 if inp.get("edit_mode") == "delete" else len(text(inp.get("new_source")).splitlines()), 0]
    edits = inp.get("edits") if name == "MultiEdit" else [inp]
    added = removed = 0
    for edit in edits if isinstance(edits, list) else []:
        if isinstance(edit, dict):
            old, new = text(edit.get("old_string")).splitlines(), text(edit.get("new_string")).splitlines()
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                if tag != "equal":
                    added, removed = added + j2 - j1, removed + i2 - i1
    return [added, removed]


def patch_lines(result, path: str) -> Optional[List[int]]:
    """The lines an edit added and removed, from the patch Claude Code logs with its result in the session's own
    transcript: exact, also for a Write over a file. None without one."""
    if not isinstance(result, dict) or result.get("filePath") != path or not isinstance(result.get("structuredPatch"), list):
        return None
    lines = [line for hunk in result["structuredPatch"] if isinstance(hunk, dict)
             for line in hunk.get("lines") or [] if isinstance(line, str)]
    if not lines and result.get("type") == "create":  # a new file comes with no patch, only its content
        return [len(text(result.get("content")).splitlines()), 0]
    return [sum(line.startswith("+") for line in lines), sum(line.startswith("-") for line in lines)]


def changed(files: dict, path: str, lines: List[int]) -> None:
    if path in files:
        files[path] = [files[path][0] + lines[0], files[path][1] + lines[1]]
    elif len(files) < FILES_KEEP:
        files[path] = list(lines)


def text(value) -> str:
    return value if isinstance(value, str) else ""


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
    ts = parse_ts(rec.get("timestamp")) if isinstance(rec.get("timestamp"), str) else None
    starter = turn_starter(rec, content)
    if starter == "human" and ts is not None:
        turn, pos = state["turn"], rec.get("turnPosition")
        n = pos.get("promptIndex") if isinstance(pos, dict) else None
        n = n if isinstance(n, int) else (turn["n"] + 1 if turn else 1)
        state["turn"] = {"n": n, "start": ts, "busy": True, "end": None, "took": None}
        state["now"] = new_turn()
        state["last"] = None  # the speed shown is that of a response to this prompt
    elif starter and state["turn"]:
        state["turn"]["busy"] = True  # an agent's message or a task notification: Claude works on the prompt again
    elif rec.get("interruptedMessageId") or text_of(content).startswith(INTERRUPTED):
        end_turn(state, ts)
    denied = rec.get("toolDenialKind")
    if isinstance(denied, str) and denied:
        state["now"]["denied"][denied] = state["now"]["denied"].get(denied, 0) + 1
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            done = state["running"].pop(block.get("tool_use_id"), None)
            if done:
                name = done["name"]
                state["counts"][name] = state["counts"].get(name, 0) + 1
                if block.get("is_error"):
                    state["errors"][name] = state["errors"].get(name, 0) + 1
                    if not denied:  # a refused call is shown as refused, not as failed
                        state["now"]["failed"] = {"name": name, "target": done.get("target") or ""}
                elif done.get("file"):
                    lines = patch_lines(rec.get("toolUseResult"), done["file"]) or done.get("lines") or [0, 0]
                    changed(state["files"], done["file"], lines)
            created = state["creating"].pop(block.get("tool_use_id"), None)
            if created is not None:
                m = CREATED.match(result_text(block))
                if block.get("is_error"):
                    state["todos"][created]["status"] = "deleted"  # the task was not created
                elif m:
                    state["task_ids"][m.group(1)] = created


def turn_starter(rec: dict, content) -> Optional[str]:
    """Who began a turn with this user record: "human" for a prompt, another kind for an agent's message or a task
    notification, None when it begins none (a tool result, text Claude Code adds). Newer Claude Code marks the records
    that begin a turn; in older ones a prompt is text the user wrote."""
    if rec.get("isMeta") or rec.get("isCompactSummary"):
        return None
    origin = rec.get("origin")
    kind = origin.get("kind") if isinstance(origin, dict) else rec.get("turnOrigin")
    if isinstance(kind, str) and kind:
        return kind
    if "promptId" in rec:  # a Claude Code that marks them, and this record is not marked
        return None
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    text = text_of(content).lstrip()
    return "human" if text and not text.startswith(NOT_PROMPTS) else None


def text_of(content) -> str:
    if isinstance(content, list):
        return "".join(b.get("text") or "" for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content if isinstance(content, str) else ""


def end_turn(state: dict, ts: Optional[float], took: Optional[float] = None) -> None:
    """Claude is done with the prompt and waits for you."""
    turn = state["turn"]
    if not turn or ts is None:
        return
    turn["busy"], turn["end"] = False, ts
    turn["took"] = took if took is not None else max(0.0, ts - turn["start"])


def system(state: dict, rec: dict) -> None:
    sub = rec.get("subtype")
    if sub == "turn_duration" and isinstance(rec.get("durationMs"), (int, float)):
        # the time since the prompt, waits for background agents included, as Claude Code itself counts it
        end_turn(state, parse_ts(rec.get("timestamp")), rec["durationMs"] / 1000)
    elif sub == "stop_hook_summary" and rec.get("hookErrors"):
        hook_failed(state, "Stop")


def attachment(state: dict, a: dict) -> None:
    kind = a.get("type")
    if kind in ("hook_non_blocking_error", "hook_blocking_error"):
        hook_failed(state, a.get("hookEvent") if isinstance(a.get("hookEvent"), str) else "hook")
    elif kind == "deferred_tools_delta":
        mcp_servers(state, a)


def hook_failed(state: dict, event: str) -> None:
    if event not in state["now"]["hooks"]:
        state["now"]["hooks"].append(event)


def mcp_servers(state: dict, a: dict) -> None:
    """An MCP server that dropped: one whose tools came in during the session and that then failed. Servers that fail
    to connect from the start fail in every session, and would be shown all the time."""
    ok = state["mcp_ok"]
    for name in a.get("addedNames") or []:
        if isinstance(name, str) and name.startswith("mcp__"):
            server = name.split("__")[1]
            if server not in ok:
                ok.append(server)
    for failed in a.get("failedMcpServers") or []:
        name = failed.get("name") if isinstance(failed, dict) else failed
        if not isinstance(name, str):
            continue
        server = re.sub(r"[^A-Za-z0-9_-]", "_", name)  # as it appears in its tools' names
        if server in ok:
            ok.remove(server)
            if name not in state["now"]["mcp"]:
                state["now"]["mcp"].append(name)


def result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        return "".join(c.get("text") or "" for c in content if isinstance(c, dict))
    return content if isinstance(content, str) else ""


def target(name: str, inp: dict) -> str:
    """What a tool works on, in a few words: a file name, a pattern, a host. Not a shell command: it is long, changes
    with every call, and nobody reads it there."""
    if name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        text = os.path.basename(str(inp.get("file_path") or inp.get("notebook_path") or ""))
    elif name in ("Grep", "Glob"):
        text = str(inp.get("pattern") or "")
    elif name == "WebFetch":
        text = str(inp.get("url") or "").split("://")[-1].split("/")[0]
    elif name == "WebSearch":
        text = str(inp.get("query") or "")
    else:
        text = ""
    return text if len(text) <= TARGET_LEN else text[:TARGET_LEN - 1] + "…"

