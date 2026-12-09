"""Subagents of the current session: how many run, how many finished, their types, tokens and cost, and the lines
they changed in each file.

Claude Code keeps them next to the session transcript:
<session-id>/subagents/**/agent-<id>.meta.json  (agentType, description, finished)
<session-id>/subagents/**/agent-<id>.jsonl      (the agent's own transcript)
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import Dict, Optional

from claude_code_statusline import session
from claude_code_statusline.pricing import Prices
from claude_code_statusline.usage import Tokens, add_tokens, cost_of, parse_file, parse_ts, total_tokens

RUNNING_SECONDS = 60  # an agent counts as running if its transcript changed this recently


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
    running = done = 0
    active = []
    for meta_path in sub.rglob("agent-*.meta.json"):
        try:
            meta = json.loads(meta_path.read_text())
        except (OSError, ValueError):
            continue
        log = meta_path.with_name(meta_path.name.replace(".meta.json", ".jsonl"))
        try:
            st = log.stat()
            key = [st.st_mtime_ns, st.st_size]
        except OSError:
            st, key = None, None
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

        types[meta.get("agentType") or "agent"] += 1
        # "finished" is not always written, so a quiet transcript also counts as done
        if meta.get("finished") is not True and st and now - st.st_mtime < RUNNING_SECONDS:
            running += 1
            active.append({"type": meta.get("agentType") or "agent", "description": meta.get("description") or "",
                           "start": started(log) or st.st_mtime})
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
        "tokens": total_tokens(tokens),
        "cost": cost_of(tokens, prices),
        "active": sorted(active, key=lambda x: x["start"]),
        "files": files,
    }


def started(log: Path) -> Optional[float]:
    """When an agent started: the time of the first record in its transcript."""
    try:
        with log.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    ts = parse_ts(json.loads(line).get("timestamp"))
                except (ValueError, AttributeError):
                    continue
                if ts is not None:
                    return ts
    except OSError:
        pass
    return None
