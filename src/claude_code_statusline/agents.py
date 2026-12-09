"""Subagents of the current session: how many run, how many finished, their types, tokens and cost, and the lines
they changed in each file.

Claude Code keeps them next to the session transcript:
<session-id>/subagents/**/agent-<id>.meta.json  (agentType, description, finished)
<session-id>/subagents/**/agent-<id>.jsonl      (the agent's own transcript)
<session-id>/subagents/workflows/<run>/journal.jsonl  (when a workflow's agents start and end)
<session-id>/workflows/<run>.json               (the workflow's status once it is over)
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Dict, Iterator, Optional, Tuple

from claude_code_statusline import session
from claude_code_statusline.pricing import Prices
from claude_code_statusline.usage import Tokens, add_tokens, cost_of, parse_file, total_tokens

RUNNING_SECONDS = 60  # an agent whose transcript changed this recently runs
WAITING_SECONDS = 15 * 60  # one waiting for the API's answer or a tool's result runs this long without writing
ENDED = ("result", "failed")  # what a workflow's journal writes when one of its agents ends
TAIL = 1 << 20  # bytes read from the end of a transcript for its last record


def agents_summary(transcript_path: Path, cache_dir: Path, prices: Prices, now: Optional[float] = None) -> Optional[dict]:
    now = time.time() if now is None else now
    sub = transcript_path.with_suffix("") / "subagents"
    if not sub.is_dir():
        return None
    session_id = transcript_path.stem
    cache_file = cache_dir / "agents" / f"{session_id}.json"
    try:
        cached: Dict[str, dict] = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cached = {}

    entries: Dict[str, dict] = {}
    tokens: Tokens = {}
    files: Dict[str, list] = {}
    types: Counter = Counter()
    running_types: Counter = Counter()
    running = done = 0
    ended: Dict[Path, Optional[set]] = {}
    for meta, log, st in each_agent(sub):
        key = [st.st_mtime_ns, st.st_size] if st else None
        hit = cached.get(str(log))
        if hit and hit.get("key") == key and "files" in hit:
            days, changed = hit["days"], hit["files"]
        else:
            days = parse_file(log, session_id, now)["days"] if st else {}
            changed = session.read(log, session_id)["files"] if st else {}
        entries[str(log)] = {"key": key, "days": days, "files": changed}
        for t in days.values():
            for model, counts in t.items():
                add_tokens(tokens, model, counts)
        for path, lines in changed.items():
            session.changed(files, path, lines)

        kind = meta.get("agentType") or "agent"
        types[kind] += 1
        if is_running(meta, log, st, now, ended):
            running += 1
            running_types[kind] += 1
        else:
            done += 1

    if not entries:
        return None
    cache_file.parent.mkdir(exist_ok=True)  # only inside an existing cache folder: uninstall may have removed it
    tmp = cache_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries))
    tmp.replace(cache_file)
    return {
        "running": running,
        "done": done,
        "types": types.most_common(),
        "running_types": running_types.most_common(),
        "tokens": total_tokens(tokens),
        "cost": cost_of(tokens, prices),
        "files": files,
    }


def each_agent(sub: Path) -> Iterator[Tuple[dict, Path, Optional[os.stat_result]]]:
    """Each agent of a session: its meta, its transcript and the transcript's stat (None when it is gone)."""
    if not sub.is_dir():
        return
    for meta_path in sub.rglob("agent-*.meta.json"):
        try:
            meta = json.loads(meta_path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        log = meta_path.with_name(meta_path.name.replace(".meta.json", ".jsonl"))
        try:
            st = log.stat()
        except OSError:
            st = None
        yield meta, log, st


def is_running(meta: dict, log: Path, st: Optional[os.stat_result], now: float,
               ended: Dict[Path, Optional[set]]) -> bool:
    """Whether an agent still works. Claude Code writes "finished" in its meta, though not always, and never for a
    workflow's agents: the workflow's journal says when one of them ended. Otherwise the transcript tells: an agent
    that wrote a moment ago works, and so, for a while longer, does one that waits for the API's answer or for a
    tool's result (a test run, a build)."""
    if meta.get("finished") is True or st is None:
        return False
    folder = log.parent
    if folder.parent.name == "workflows":
        if folder not in ended:
            ended[folder] = workflow_ended(folder)
        over = ended[folder]
        if over is None or log.stem[len("agent-"):] in over:
            return False
    quiet = now - st.st_mtime
    return quiet < RUNNING_SECONDS or (quiet < WAITING_SECONDS and waits(last_record(log)))


def workflow_ended(folder: Path) -> Optional[set]:
    """The ids of the agents of a workflow (<session>/subagents/workflows/<run>/) that ended, from its journal; None
    when the whole workflow is over, as its own record (<session>/workflows/<run>.json) says."""
    try:
        status = json.loads((folder.parents[2] / "workflows" / f"{folder.name}.json").read_text()).get("status")
    except (OSError, ValueError, AttributeError):
        status = None
    if status not in (None, "running", "pending"):
        return None
    ids = set()
    try:
        with (folder / "journal.jsonl").open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("type") in ENDED:
                    ids.add(record.get("agentId"))
    except OSError:
        pass
    return ids


def last_record(log: Path) -> dict:
    """The last whole record of a transcript; {} when it cannot be read, is still being written, or is longer than
    what is read of the end."""
    try:
        with log.open("rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - TAIL))
            tail = f.read()
    except OSError:
        return {}
    lines = tail.rstrip(b"\n").rsplit(b"\n", 1)
    if len(lines) < 2 and size > TAIL:
        return {}
    try:
        record = json.loads(lines[-1])
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def waits(record: dict) -> bool:
    """Whether a transcript ends where its agent waits: a request sent to the API, or a tool called and not answered."""
    if record.get("type") == "api-request":
        return True
    content = (record.get("message") or {}).get("content") if record.get("type") == "assistant" else None
    return isinstance(content, list) and any(isinstance(c, dict) and c.get("type") == "tool_use" for c in content)
