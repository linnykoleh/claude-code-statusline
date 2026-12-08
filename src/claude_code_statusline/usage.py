"""Token usage from Claude Code transcripts, bucketed by day.

Claude Code writes each session to <projects>/<project>/<session-id>.jsonl and the transcripts of
its subagents to <projects>/<project>/<session-id>/subagents/**/*.jsonl. Every assistant record
carries the model and the token usage of one API response.

Each transcript is read once and cached; it is read again only when it changes.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from claude_code_statusline.pricing import Prices, price_for

KINDS = ("input", "output", "cache_write", "cache_write_1h", "cache_read")
CACHE_VERSION = 2
RECENT_SECONDS = 24 * 3600  # per-response detail is kept this long, for the 5-hour burn rate

# {model: [input, output, cache_write, cache_write_1h, cache_read]}
Tokens = Dict[str, List[int]]


def tokens_of(usage: dict) -> List[int]:
    written = usage.get("cache_creation_input_tokens") or 0
    written_1h = min((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0, written)
    return [
        usage.get("input_tokens") or 0,
        usage.get("output_tokens") or 0,
        written - written_1h,
        written_1h,
        usage.get("cache_read_input_tokens") or 0,
    ]


def add_tokens(into: Tokens, model: str, counts: List[int]) -> None:
    mine = into.setdefault(model, [0] * len(KINDS))
    for i, v in enumerate(counts):
        mine[i] += v


def total_tokens(tokens: Tokens) -> int:
    return sum(sum(v) for v in tokens.values())


def cost_of(tokens: Tokens, prices: Prices) -> Optional[float]:
    """API-equivalent cost in USD; None when no price is known for a model that was used."""
    total = 0.0
    for model, counts in tokens.items():
        if not any(counts):
            continue
        p = price_for(model, prices)
        if p is None:
            return None
        total += sum(n * p.get(kind, p.get("cache_write", 0.0)) for n, kind in zip(counts, KINDS))
    return total


def parse_ts(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def records(path: Path) -> Iterator[dict]:
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    yield rec
    except OSError:
        return


def owner_session(path: Path, projects_dir: Path) -> str:
    """Session id a transcript belongs to: its own name, or the session folder of a subagent."""
    rel = path.relative_to(projects_dir).parts
    return path.stem if len(rel) == 2 else rel[1]


def parse_file(path: Path, session_id: str, now: float) -> dict:
    """Usage of one transcript: per local day, plus per response for the last 24 hours, and how long Claude worked on
    its prompts."""
    days: Dict[str, Tokens] = {}
    recent: List[list] = []
    seen = set()
    cwd = ""
    last_ts = None
    prompt, worked = None, {}  # {prompt: seconds}
    for rec in records(path):
        if not cwd and rec.get("cwd"):
            cwd = rec["cwd"]
        if rec.get("type") == "user" and human_prompt(rec):
            prompt = rec.get("timestamp")
        elif rec.get("type") == "system" and rec.get("subtype") == "turn_duration" and prompt is not None:
            # counted from the prompt, so a prompt Claude came back to after its agents ended has its last one
            took = rec.get("durationMs")
            if isinstance(took, (int, float)):
                worked[prompt] = max(worked.get(prompt, 0), took / 1000)
        if rec.get("type") != "assistant":
            continue
        # A resumed or forked session can carry records copied from the session it came from;
        # they are counted in their own session.
        if rec.get("sessionId") not in (None, session_id):
            continue
        msg = rec.get("message") or {}
        ts = parse_ts(rec.get("timestamp"))
        if not msg.get("usage") or not msg.get("model") or ts is None:
            continue
        key = (msg.get("id"), rec.get("requestId"))  # one response is often logged several times
        if key in seen:
            continue
        seen.add(key)
        counts = tokens_of(msg["usage"])
        add_tokens(days.setdefault(date.fromtimestamp(ts).isoformat(), {}), msg["model"], counts)
        if now - ts < RECENT_SECONDS:
            recent.append([ts, msg["model"], counts])
        last_ts = ts if last_ts is None else max(last_ts, ts)
    return {"days": days, "recent": recent, "cwd": cwd, "last_ts": last_ts, "worked": sum(worked.values())}


def human_prompt(rec: dict) -> bool:
    origin = rec.get("origin")
    return (origin.get("kind") if isinstance(origin, dict) else rec.get("turnOrigin")) == "human"


def transcript_files(projects_dir: Path) -> Iterator[Path]:
    yield from projects_dir.glob("*/*.jsonl")
    yield from projects_dir.glob("*/*/subagents/**/*.jsonl")


def scan(projects_dir: Path, cache_dir: Path, now: Optional[float] = None) -> Dict[str, dict]:
    """{transcript path: parsed usage} for every transcript, reading only changed files."""
    now = time.time() if now is None else now
    cache_file = cache_dir / "transcripts.json"
    try:
        cached = json.loads(cache_file.read_text())
        cached = cached.get("files", {}) if cached.get("version") == CACHE_VERSION else {}
    except (OSError, ValueError):
        cached = {}

    result: Dict[str, dict] = {}
    entries: Dict[str, dict] = {}
    for path in transcript_files(projects_dir):
        try:
            st = path.stat()
        except OSError:
            continue
        key = [st.st_mtime_ns, st.st_size]
        hit = cached.get(str(path))
        data = hit["data"] if hit and hit.get("key") == key else parse_file(path, owner_session(path, projects_dir), now)
        entries[str(path)] = {"key": key, "data": data}
        result[str(path)] = data

    # no mkdir: the refresh creates the cache folder when it starts, and an uninstall that removed it since wins
    tmp = cache_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": CACHE_VERSION, "files": entries}))
    tmp.replace(cache_file)
    return result


def daily_tokens(files: Dict[str, dict]) -> Dict[str, Tokens]:
    """{YYYY-MM-DD: tokens} over all transcripts."""
    out: Dict[str, Tokens] = {}
    for data in files.values():
        for day, tokens in data["days"].items():
            bucket = out.setdefault(day, {})
            for model, counts in tokens.items():
                add_tokens(bucket, model, counts)
    return out


def recent_responses(files: Dict[str, dict], since: float) -> List[Tuple[float, str, List[int]]]:
    out = [(ts, model, counts) for data in files.values() for ts, model, counts in data["recent"] if ts >= since]
    return sorted(out, key=lambda r: r[0])
