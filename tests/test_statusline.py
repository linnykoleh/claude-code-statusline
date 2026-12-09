import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from claude_code_statusline import cli, pricing, render, session
from claude_code_statusline.agents import agents_summary
from claude_code_statusline.config import load_config
from claude_code_statusline.stats import burn_rate, count_commits, months_ago, summarize
from claude_code_statusline.usage import cost_of, parse_file, scan

PRICES = {"claude-opus-5-5": {"input": 4e-6, "output": 2e-5, "cache_write": 5e-6, "cache_write_1h": 8e-6, "cache_read": 2e-7}}
SID = "11111111-2222-3333-4444-555555555555"
USAGE = {"input_tokens": 10, "output_tokens": 100, "cache_creation_input_tokens": 1000,
         "cache_creation": {"ephemeral_1h_input_tokens": 1000}, "cache_read_input_tokens": 5000}
ONE_RESPONSE = 10 * 4e-6 + 100 * 2e-5 + 1000 * 8e-6 + 5000 * 2e-7


def plain(text: str) -> str:
    return re.sub(r"\x1b\]8;;[^\x1b]*\x1b\\", "", re.sub(r"\x1b\[[0-9;]*m", "", text))


DIMMED, UNSTYLED = {("2",)}, {()}


def style(line: str, text: str) -> set:
    """The SGR codes in force over each occurrence of text in the line, as the terminal draws it (spaces aside)."""
    chars, codes = [], ()
    for m in re.finditer(r"\x1b\[([0-9;]*)m|\x1b\]8;;[^\x1b]*\x1b\\|(.)", line, re.S):
        if m.group(1) is not None:
            codes = () if m.group(1) in ("", "0") else codes + tuple(m.group(1).split(";"))
        elif m.group(2) is not None:
            chars.append((m.group(2), codes))
    visible = "".join(ch for ch, _ in chars)
    starts = [m.start() for m in re.finditer(re.escape(text), visible)]
    assert starts, f"{text!r} is not in {visible!r}"
    return {chars[i][1] for start in starts for i in range(start, start + len(text)) if not visible[i].isspace()}


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def assistant(msg_id, ts, session_id=SID, request_id="req"):
    return {"type": "assistant", "sessionId": session_id, "timestamp": iso(ts), "requestId": request_id,
            "cwd": "/code/payments-api", "message": {"id": msg_id, "model": "claude-opus-5-5", "usage": USAGE}}


def write_jsonl(path: Path, records) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    return path


# --- usage ---

def test_each_response_counts_once_and_copies_from_other_sessions_do_not(tmp_path):
    now = time.time()
    f = write_jsonl(tmp_path / "p" / f"{SID}.jsonl", [
        assistant("m1", now - 60), assistant("m1", now - 59),  # the same response logged twice
        assistant("m2", now - 30, session_id="another-session"),
    ])
    data = parse_file(f, SID, now)
    (tokens,) = data["days"].values()
    assert cost_of(tokens, PRICES) == pytest.approx(ONE_RESPONSE)
    assert data["cwd"] == "/code/payments-api"
    assert len(data["recent"]) == 1


def turn_took(ts, seconds):
    return {"type": "system", "subtype": "turn_duration", "durationMs": seconds * 1000, "sessionId": SID,
            "timestamp": iso(ts)}


def test_the_time_claude_worked_counts_each_prompt_once(tmp_path):
    now = time.time()
    f = write_jsonl(tmp_path / "p" / f"{SID}.jsonl", [
        prompt(now - 3000, n=1), turn_took(now - 2944, 56),
        prompt(now - 2000, kind="peer"), turn_took(now - 1810, 1190),  # back to prompt 1: counted from it again
        prompt(now - 600, n=2), turn_took(now - 580, 20),
    ])
    assert parse_file(f, SID, now)["worked"] == 1210


def test_scan_includes_subagents_and_reuses_cache(tmp_path):
    projects, cache, now = tmp_path / "projects", tmp_path / "cache", time.time()
    cache.mkdir()
    write_jsonl(projects / "-code-payments-api" / f"{SID}.jsonl", [assistant("m1", now - 60)])
    write_jsonl(projects / "-code-payments-api" / SID / "subagents" / "agent-a1.jsonl", [assistant("m2", now - 50)])
    assert len(scan(projects, cache, now)) == 2

    # an unchanged transcript is not read again
    index = json.loads((cache / "transcripts.json").read_text())
    for entry in index["files"].values():
        entry["data"]["cwd"] = "from-cache"
    (cache / "transcripts.json").write_text(json.dumps(index))
    assert {d["cwd"] for d in scan(projects, cache, now).values()} == {"from-cache"}


# --- stats ---

def test_summary_periods_and_average(tmp_path):
    projects, now = tmp_path / "projects", time.time()
    write_jsonl(projects / "-code-payments-api" / f"{SID}.jsonl", [
        assistant("today", now - 10),
        assistant("days-ago-1", now - 3 * 86400),
        assistant("days-ago-2", now - 5 * 86400),
        assistant("long-ago", now - 100 * 86400),
    ])
    (tmp_path / "cache").mkdir()
    s = summarize(projects, tmp_path / "cache", PRICES, now)
    assert s["today"]["cost"] == pytest.approx(ONE_RESPONSE)
    assert s["last_30_days"]["cost"] == pytest.approx(3 * ONE_RESPONSE)
    assert s["last_6_months"]["cost"] == pytest.approx(4 * ONE_RESPONSE)
    assert s["avg_day_cost"] == pytest.approx(ONE_RESPONSE)


def test_each_project_you_worked_in_lately_has_its_totals(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    projects, now = tmp_path / "projects", time.time()
    repo = tmp_path / "payments-api"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "dev@example.com")
    monkeypatch.setenv("GIT_COMMITTER_DATE", datetime.fromtimestamp(now - 2 * 86400).isoformat())
    git(repo, "commit", "-q", "--allow-empty", "-m", "before today")
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    for i in range(2):
        git(repo, "commit", "-q", "--allow-empty", "-m", f"change {i}")
    here = projects / "-code-payments-api"
    write_jsonl(here / f"{SID}.jsonl", [dict(assistant("m1", now - 3 * 86400), cwd=str(repo)),
                                         prompt(now - 600, n=1), turn_took(now - 300, 300)])
    write_jsonl(here / "s2.jsonl", [dict(assistant("m2", now - 60, session_id="s2"), cwd=str(repo))])
    write_jsonl(here / SID / "subagents" / "agent-a1.jsonl", [assistant("m3", now - 50)])
    write_jsonl(projects / "-code-old" / "s3.jsonl", [dict(assistant("m4", now - 40 * 86400, session_id="s3"))])
    (tmp_path / "cache").mkdir()
    totals = summarize(projects, tmp_path / "cache", PRICES, now)["projects"]
    assert list(totals) == ["-code-payments-api"]  # not one you left more than 30 days ago
    mine = totals["-code-payments-api"]
    assert mine["cost"] == pytest.approx(3 * ONE_RESPONSE)  # its sessions and their subagents
    assert (mine["sessions"], mine["worked"], mine["commits"]) == (2, 300, 3)
    assert mine["commits_today"] == 2  # the work line's: in this project only, since midnight
    assert mine["since"] == date.fromtimestamp(now - 3 * 86400).isoformat()


def test_burn_rate_without_a_limit_guesses_the_block_as_ccusage():
    start = 1_800_000_000 - 1_800_000_000 % 3600  # a full hour
    files = {"f": {"recent": [[start + 600, "claude-opus-5-5", [0, 0, 0, 0, 0]],
                              [start + 4200, "claude-opus-5-5", [0, 1000, 0, 0, 0]]]}}
    b = burn_rate(files, PRICES, now=start + 4300)
    assert b["ends"] == start + 5 * 3600
    assert b["per_hour"] == pytest.approx(1000 * 2e-5)  # one hour between first and last response
    # after 5 hours of silence there is no active block
    assert burn_rate(files, PRICES, now=start + 4200 + 5 * 3600) is None


def test_burn_rate_keeps_to_the_window_of_the_five_hour_limit():
    hour = 1_800_000_000 - 1_800_000_000 % 3600
    resets = hour + 5 * 3600 + 3000  # the 5h bar resets at 13:50, so the window began at 08:50, not at 08:00
    files = {"f": {"recent": [[hour + 2000, "claude-opus-5-5", [0, 5000, 0, 0, 0]],  # 08:33, the window before
                              [hour + 3599, "claude-opus-5-5", [0, 0, 0, 0, 0]],
                              [hour + 7199, "claude-opus-5-5", [0, 1000, 0, 0, 0]]]}}
    b = burn_rate(files, PRICES, now=hour + 4 * 3600, resets_at=resets)
    assert b["ends"] == resets  # not 13:00, where a block from the full hour would end
    assert b["per_hour"] == pytest.approx(1000 * 2e-5)  # 08:33 is left out
    assert b["projected"] == pytest.approx(1000 * 2e-5 * (1 + (resets - hour - 4 * 3600) / 3600))
    # once the window has reset nothing burns in the next until a request brings its limit
    assert burn_rate(files, PRICES, now=resets, resets_at=resets) is None


def test_months_ago_clamps_the_day():
    assert months_ago(date(2026, 8, 31), 6) == date(2026, 2, 28)
    assert months_ago(date(2026, 3, 15), 6) == date(2025, 9, 15)


# --- agents ---

def test_agents_running_done_types_and_cost(tmp_path):
    now = time.time()
    transcript = write_jsonl(tmp_path / "p" / f"{SID}.jsonl", [])
    sub = transcript.with_suffix("") / "subagents"
    for name, kind, finished, ago in [("a1", "Explore", True, 30), ("a2", "Explore", None, 20), ("a3", "Plan", None, 5)]:
        write_jsonl(sub / f"agent-{name}.jsonl", [
            assistant(f"m-{name}", now - ago),
            tool_use(f"w-{name}", "Write", now - ago, file_path="/code/notes.md", content="one\ntwo\n"),
            tool_result(f"w-{name}", now - ago)])
        meta = {"agentType": kind, "description": f"Task {name}"} | ({"finished": finished} if finished else {})
        (sub / f"agent-{name}.meta.json").write_text(json.dumps(meta))
    (tmp_path / "cache").mkdir()
    a = agents_summary(transcript, tmp_path / "cache", PRICES, now)
    assert (a["running"], a["done"]) == (2, 1)  # a1 says finished; a2 and a3 wrote seconds ago
    assert dict(a["running_types"]) == {"Explore": 1, "Plan": 1}
    assert dict(a["types"]) == {"Explore": 2, "Plan": 1}
    assert a["cost"] == pytest.approx(3 * ONE_RESPONSE)
    assert a["files"] == {"/code/notes.md": [6, 0]}  # each of the three wrote it
    assert agents_summary(transcript, tmp_path / "cache", PRICES, now + 120)["running"] == 0


def test_an_agent_that_waits_for_a_tool_or_the_api_still_runs(tmp_path):
    now = time.time()
    transcript = write_jsonl(tmp_path / "p" / f"{SID}.jsonl", [])
    sub = transcript.with_suffix("") / "subagents"

    def agent(name, records, quiet, **meta):
        log = write_jsonl(sub / f"agent-{name}.jsonl", records)
        os.utime(log, (now - quiet, now - quiet))
        (sub / f"agent-{name}.meta.json").write_text(json.dumps({"agentType": "Explore", **meta}))

    agent("tests", [tool_use("b1", "Bash", now - 300, command="pytest")], 300)  # a five-minute test run
    agent("asks", [tool_result("b2", now - 200), {"type": "api-request", "agentId": "asks"}], 200)  # a long answer
    agent("quiet", [tool_result("b3", now - 300)], 300)  # got its result and never went on: it was stopped
    agent("gone", [tool_use("b4", "Bash", now - 1200, command="make")], 1200)  # longer than any tool may take
    agent("done", [tool_use("b5", "Bash", now - 5, command="ls")], 5, finished=True)
    assert agents_summary(transcript, tmp_path, PRICES, now)["running"] == 2


def test_a_workflows_agents_end_by_its_journal(tmp_path):
    now = time.time()
    transcript = write_jsonl(tmp_path / "p" / f"{SID}.jsonl", [])
    run = transcript.with_suffix("") / "subagents" / "workflows" / "wf_1"
    for name in ("a1", "a2", "a3"):
        write_jsonl(run / f"agent-{name}.jsonl", [assistant(f"m-{name}", now - 5)])
        (run / f"agent-{name}.meta.json").write_text(json.dumps({"agentType": "workflow-subagent"}))
    write_jsonl(run / "journal.jsonl", [{"type": "launched"}] + [
        {"type": "started", "agentId": name} for name in ("a1", "a2", "a3")] + [
        {"type": "result", "agentId": "a1"}, {"type": "failed", "agentId": "a2"}])
    a = agents_summary(transcript, tmp_path, PRICES, now)
    assert (a["running"], a["done"]) == (1, 2)
    state = transcript.with_suffix("") / "workflows" / "wf_1.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"status": "killed"}))  # the whole workflow is over, whatever its journal says
    assert agents_summary(transcript, tmp_path, PRICES, now)["running"] == 0


# --- the session: tools, todos, name, tokens ---

def tool_use(tool_id, name, ts, session_id=SID, **inp):
    return {"type": "assistant", "sessionId": session_id, "timestamp": iso(ts),
            "message": {"id": f"m-{tool_id}", "content": [{"type": "tool_use", "id": tool_id, "name": name, "input": inp}]}}


def tool_result(tool_id, ts, error=False):
    return {"type": "user", "sessionId": SID, "timestamp": iso(ts),
            "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "is_error": error}]}}


def test_session_tools_running_and_done(tmp_path):
    now = time.time()
    t = write_jsonl(tmp_path / f"{SID}.jsonl", [
        tool_use("t1", "Read", now - 9, file_path="/code/payments/refund.py"), tool_result("t1", now - 8),
        tool_use("t2", "Read", now - 7, file_path="/code/payments/api.py"), tool_result("t2", now - 6, error=True),
        tool_use("t3", "Bash", now - 5, command="pytest tests/test_refund.py -q\nmore"),
        tool_use("t4", "Agent", now - 4, subagent_type="Explore", description="Find it"),
        tool_use("t5", "TodoWrite", now - 3, todos=[]),
    ])
    s = session.read(t, SID)
    assert s["counts"] == {"Read": 2}
    assert [(r["name"], r["target"]) for r in s["running"].values()] == [("Bash", "")]  # not its command


def test_session_todos_and_tasks(tmp_path):
    now = time.time()
    todos = [{"content": "Write the test", "status": "completed", "activeForm": "Writing the test"},
             {"content": "Add the retry limit", "status": "in_progress", "activeForm": "Adding the retry limit"},
             {"content": "Update the docs", "status": "pending", "activeForm": "Updating the docs"}]
    t = write_jsonl(tmp_path / f"{SID}.jsonl", [tool_use("t1", "TodoWrite", now, todos=todos)])
    assert [(x["content"], x["status"]) for x in session.read(t, SID)["todos"]] == [
        ("Write the test", "completed"), ("Add the retry limit", "in_progress"), ("Update the docs", "pending")]

    t = write_jsonl(tmp_path / "tasks.jsonl", [
        tool_use("c1", "TaskCreate", now, sessionId=None, subject="Plan the change"),
        tool_use("c2", "TaskCreate", now, subject="Make the change"),
        tool_use("u1", "TaskUpdate", now, taskId="1", status="completed"),
        tool_use("u2", "TaskUpdate", now, taskId="2", status="in_progress"),
    ])
    assert [(x["content"], x["status"]) for x in session.read(t, SID)["todos"]] == [
        ("Plan the change", "completed"), ("Make the change", "in_progress")]


def test_session_name_and_tokens(tmp_path):
    now = time.time()
    t = write_jsonl(tmp_path / f"{SID}.jsonl", [
        {"type": "custom-title", "customTitle": "First name", "sessionId": SID},
        assistant("m1", now - 60), assistant("m1", now - 59),  # one response, logged twice
        assistant("m9", now - 50, session_id="another-session"),  # copied from the session this one came from
        {"type": "custom-title", "customTitle": "Refund retries", "sessionId": SID},
    ])
    s = session.read(t, SID)
    assert s["title"] == "Refund retries"
    assert s["tokens"] == [10, 100, 1000, 5000]  # input, output, cache written, cache read


def prompt(ts, text="Fix the refunds", n=None, kind="human", **extra):
    """A user record that begins a turn, as newer Claude Code writes it (older ones leave out origin and promptId)."""
    rec = {"type": "user", "sessionId": SID, "timestamp": iso(ts), "promptId": f"p-{ts}", "origin": {"kind": kind},
           "message": {"role": "user", "content": text}, **extra}
    if n is not None:
        rec["turnPosition"] = {"promptIndex": n, "turnIndex": n}
    return rec


def answer(ts, stop="end_turn", msg_id=None, **extra):
    return {"type": "assistant", "sessionId": SID, "timestamp": iso(ts), "requestId": "r",
            "message": {"id": msg_id or f"a-{ts}", "stop_reason": stop, "content": [{"type": "text", "text": "ok"}]},
            **extra}


def test_session_follows_the_turn_of_each_prompt(tmp_path):
    base = 1_000_000.0
    records = [prompt(base, n=4), tool_use("t1", "Read", base + 2, file_path="/x/a.py")]
    t = write_jsonl(tmp_path / f"{SID}.jsonl", records)
    s = session.read(t, SID)
    assert s["turn"] == {"n": 4, "start": base, "busy": True, "end": None, "took": None}
    records += [tool_result("t1", base + 3), answer(base + 20)]
    s = session.read(write_jsonl(t, records), SID, s)
    assert s["turn"] == {"n": 4, "start": base, "busy": False, "end": base + 20, "took": 20}
    # Claude Code's own count of the turn wins, and an agent's message later starts work on the prompt again
    records += [{"type": "system", "subtype": "turn_duration", "durationMs": 21_500, "sessionId": SID,
                 "timestamp": iso(base + 21)}, prompt(base + 300, kind="peer")]
    s = session.read(write_jsonl(t, records), SID, s)
    assert s["turn"] == {"n": 4, "start": base, "busy": True, "end": base + 21, "took": 21.5}
    records += [answer(base + 310), prompt(base + 400, "Thanks", kind="task-notification")]
    assert session.read(write_jsonl(t, records), SID, s)["turn"]["busy"] is True


def test_session_counts_prompts_and_their_ends_in_older_claude_code(tmp_path):
    base = 1_000_000.0
    old = [{"type": "user", "sessionId": SID, "timestamp": iso(base + i * 100), "message": {"content": text}}
           for i, text in enumerate(["Fix the refunds", "<command-name>/clear</command-name>",
                                     [{"type": "text", "text": "And the retries"}]])]
    t = write_jsonl(tmp_path / f"{SID}.jsonl", old + [
        {"type": "user", "sessionId": SID, "timestamp": iso(base + 250), "isMeta": True, "message": {"content": "x"}}])
    assert session.read(t, SID)["turn"] == {"n": 2, "start": base + 200, "busy": True, "end": None, "took": None}
    t = write_jsonl(t, old + [{"type": "user", "sessionId": SID, "timestamp": iso(base + 230),
                               "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}])
    assert session.read(t, SID)["turn"] == {"n": 2, "start": base + 200, "busy": False, "end": base + 230, "took": 30}


def test_session_keeps_what_went_wrong_in_the_turn(tmp_path):
    base = 1_000_000.0
    records = [
        prompt(base, n=1),
        tool_use("t1", "Edit", base + 1, file_path="/x/refund.py"), tool_result("t1", base + 2, error=True),
        tool_use("t2", "Edit", base + 3, file_path="/x/retry.py"),
        dict(tool_result("t2", base + 4, error=True), toolDenialKind="automode-blocked"),
        tool_use("t3", "Bash", base + 5, command="ls"), tool_result("t3", base + 6),
        answer(base + 7, stop="stop_sequence", isApiErrorMessage=True, apiErrorStatus=429, error="rate_limit"),
        answer(base + 8, stop="stop_sequence", isApiErrorMessage=True, error="server_error"),
        {"type": "attachment", "sessionId": SID, "timestamp": iso(base + 9),
         "attachment": {"type": "hook_non_blocking_error", "hookEvent": "PreToolUse", "exitCode": 1}},
        {"type": "system", "subtype": "stop_hook_summary", "sessionId": SID, "timestamp": iso(base + 10),
         "hookErrors": ["exit 1"]},
    ]
    t = write_jsonl(tmp_path / f"{SID}.jsonl", records)
    s = session.read(t, SID)
    assert s["counts"] == {"Edit": 2, "Bash": 1} and s["errors"] == {"Edit": 2}
    assert s["now"]["failed"] == {"name": "Edit", "target": "refund.py"}  # the refused call is not a failure
    assert s["now"]["denied"] == {"automode-blocked": 1}
    assert s["now"]["api"] == {"n": 2, "status": "server_error"}
    assert s["now"]["hooks"] == ["PreToolUse", "Stop"]
    s = session.read(write_jsonl(t, records + [prompt(base + 60, n=2)]), SID, s)
    assert s["now"] == session.new_turn() and s["errors"] == {"Edit": 2}  # a new prompt starts afresh


def test_session_counts_the_lines_it_changed_in_each_file(tmp_path):
    base = 1_000_000.0
    patch = {"filePath": "/x/api.py", "structuredPatch": [{"lines": [" keep", "-old", "+new", "+more"]}]}
    created = {"type": "create", "filePath": "/x/new.py", "content": "1\n2\n3\n", "structuredPatch": []}
    t = write_jsonl(tmp_path / f"{SID}.jsonl", [
        # without a patch, as in the transcript of a subagent: judged from the input
        tool_use("t1", "Edit", base, file_path="/x/refund.py", old_string="a\nb\nc", new_string="a\nB\nc\nd"),
        tool_result("t1", base + 1),
        tool_use("t2", "Write", base + 2, file_path="/x/retry.py", content="one\ntwo\n"), tool_result("t2", base + 3),
        tool_use("t3", "MultiEdit", base + 4, file_path="/x/refund.py",
                 edits=[{"old_string": "x", "new_string": "y"}, {"old_string": "gone\n", "new_string": ""}]),
        tool_result("t3", base + 5),
        # with Claude Code's patch, as in the session's own transcript: exact, also for a Write over a file
        tool_use("t4", "Write", base + 6, file_path="/x/api.py", content="keep\nnew\nmore\n"),
        dict(tool_result("t4", base + 7), toolUseResult=patch),
        tool_use("t5", "Write", base + 8, file_path="/x/new.py", content="1\n2\n3\n"),
        dict(tool_result("t5", base + 9), toolUseResult=created),
        tool_use("t6", "Edit", base + 10, file_path="/x/api.py", old_string="a", new_string="b"),
        tool_result("t6", base + 11, error=True),  # failed: changed nothing
        tool_use("t7", "Read", base + 12, file_path="/x/models.py"), tool_result("t7", base + 13),
        tool_use("t8", "NotebookEdit", base + 14, notebook_path="/x/a.ipynb", new_source="x"),  # no result yet
    ])
    assert session.read(t, SID)["files"] == {"/x/refund.py": [3, 3], "/x/retry.py": [2, 0], "/x/api.py": [2, 1],
                                             "/x/new.py": [3, 0]}


def test_session_knows_the_skill_and_effort(tmp_path):
    base = 1_000_000.0
    records = [prompt(base, n=1), tool_use("t1", "Skill", base + 1, skill="superpowers:test-driven-development")]
    s = session.read(write_jsonl(tmp_path / f"{SID}.jsonl", records), SID)
    assert s["now"]["skill"] == "superpowers:test-driven-development"
    records += [answer(base + 2, stop="tool_use", perTurnEffort="max", attributionSkill="deep-research")]
    s = session.read(write_jsonl(tmp_path / f"{SID}.jsonl", records), SID)
    assert (s["now"]["skill"], s["now"]["effort"]) == ("deep-research", "max")


def test_session_reports_an_mcp_server_that_dropped_not_one_that_never_connected(tmp_path):
    def delta(ts, added=(), failed=()):
        return {"type": "attachment", "sessionId": SID, "timestamp": iso(ts),
                "attachment": {"type": "deferred_tools_delta", "addedNames": list(added),
                               "failedMcpServers": [{"name": n, "error": "ECONNREFUSED"} for n in failed]}}

    base = 1_000_000.0
    records = [delta(base, added=["Read", "mcp__claude_ai_Jira__jira_search"], failed=["clion"]), prompt(base + 1),
               delta(base + 2, failed=["clion", "claude.ai Jira"])]
    s = session.read(write_jsonl(tmp_path / f"{SID}.jsonl", records), SID)
    assert s["now"]["mcp"] == ["claude.ai Jira"]
    s = session.read(write_jsonl(tmp_path / f"{SID}.jsonl", records + [prompt(base + 3),
                                                                      delta(base + 4, failed=["claude.ai Jira"])]), SID)
    assert s["now"]["mcp"] == []  # told once; it is not back


def test_session_reads_only_what_was_added(tmp_path):
    now = time.time()
    t = tmp_path / f"{SID}.jsonl"
    records = [tool_use("t1", "Read", now - 9, file_path="/a.py"), tool_result("t1", now - 8),
               assistant("m1", now - 7), tool_use("t2", "Grep", now - 6, pattern="retry")]
    write_jsonl(t, records[:2])
    first = session.read(t, SID)
    with t.open("a") as f:
        f.write("\n".join(json.dumps(r) for r in records[2:]) + "\n" + '{"type": "assist')  # the last record is half written
    second = session.read(t, SID, first)
    assert second["offset"] == t.stat().st_size - len('{"type": "assist')
    full = session.read(write_jsonl(tmp_path / "all.jsonl", records), SID)
    for key in ("counts", "running", "tokens"):
        assert second[key] == full[key]


def test_session_reads_a_long_transcript_in_chunks(tmp_path, monkeypatch):
    now = time.time()
    todos = [{"content": "Add the retry limit", "status": "in_progress", "activeForm": ""}]
    records = ([{"type": "custom-title", "customTitle": "Refund retries", "sessionId": SID},
                tool_use("t0", "TodoWrite", now - 99, todos=todos)]
               + [r for i in range(50) for r in (tool_use(f"f{i}", "Read", now - 90, file_path=f"/x{i}.py"),
                                                  tool_result(f"f{i}", now - 89))]
               + [tool_use("t9", "Bash", now - 1, command="ls")])
    t = write_jsonl(tmp_path / f"{SID}.jsonl", records)
    monkeypatch.setattr(session, "CHUNK", 300)  # smaller than many records
    s = session.read(t, SID)
    assert s["title"] == "Refund retries" and s["todos"][0]["content"] == "Add the retry limit"
    assert s["counts"] == {"Read": 50} and list(s["running"]) == ["t9"]
    assert s["offset"] == t.stat().st_size


def test_session_skips_records_it_cannot_read(tmp_path):
    now = time.time()
    t = write_jsonl(tmp_path / f"{SID}.jsonl", [
        tool_use("t1", "Bash", now - 3, command=" \n"),  # only whitespace
        {"type": "assistant", "sessionId": SID, "message": "not an object"},
        {"type": "user", "sessionId": SID, "message": {"content": [{"type": "tool_result"}, "text"]}},
        tool_use("t2", "Read", now - 1, file_path="/a.py"),
    ])
    s = session.read(t, SID)
    assert s["offset"] == t.stat().st_size
    assert [(r["name"], r["target"]) for r in s["running"].values()] == [("Bash", ""), ("Read", "a.py")]


def test_session_speed_of_the_last_response(tmp_path):
    base = int(time.time()) - 60

    def block(ts, msg_id, out):  # Claude Code writes one record per block of a response, all with its usage
        return {"type": "assistant", "sessionId": SID, "timestamp": iso(ts), "requestId": f"r-{msg_id}",
                "message": {"id": msg_id, "model": "claude-opus-5-5", "usage": dict(USAGE, output_tokens=out),
                            "content": []}}

    t = write_jsonl(tmp_path / f"{SID}.jsonl", [
        tool_result("t0", base),
        {"type": "attachment", "sessionId": SID, "timestamp": iso(base + 3)},  # written while the response runs
        block(base + 4, "m1", 420), block(base + 10, "m1", 420),  # 420 tokens in 10 s
    ])
    s = session.read(t, SID)
    assert session.speed(s) == pytest.approx(42.0)
    with t.open("a") as f:
        f.write(json.dumps(tool_result("t1", base + 20)) + "\n" + json.dumps(block(base + 25, "m2", 1000)) + "\n")
    s = session.read(t, SID, s)
    assert session.speed(s) == pytest.approx(200.0)  # timed from the tool result
    with t.open("a") as f:
        f.write(json.dumps(prompt(base + 600, n=2)) + "\n")
    assert session.speed(session.read(t, SID, s)) is None  # a new prompt: no answer to it yet



def test_session_tasks_follow_the_ids_claude_code_gives_them(tmp_path):
    now = time.time()

    def result(tool_id, text, error=False):
        return {"type": "user", "sessionId": SID, "timestamp": iso(now),
                "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "is_error": error,
                                         "content": [{"type": "text", "text": text}]}]}}

    t = write_jsonl(tmp_path / f"{SID}.jsonl", [
        tool_use("c1", "TaskCreate", now, subject="Plan"), result("c1", "Task #4 created successfully: Plan"),
        tool_use("c2", "TaskCreate", now, subject="Broken"), result("c2", "InputValidationError", error=True),
        tool_use("c3", "TaskCreate", now, subject="Build"), result("c3", "Task #5 created successfully: Build"),
        tool_use("u1", "TaskUpdate", now, taskId="4", status="completed"),
        tool_use("u2", "TaskUpdate", now, taskId="5", status="in_progress"),
    ])
    todos = session.read(t, SID)["todos"]
    assert plain(render.todos_line(todos)) == "▸ Build (1/2)"


# --- render ---

def test_formatting():
    assert render.fmt_tokens(5_182_638_560) == "5.1B"
    assert render.fmt_tokens(190_643_849) == "190M"
    assert render.fmt_tokens(1_534_000) == "1.5M"
    assert render.fmt_tokens(103_000) == "103k"
    assert render.fmt_usd(3032.5) == "$3k"
    assert render.fmt_usd(1653.2) == "$1.6k"
    assert render.fmt_usd(84.9) == "$84"
    assert render.fmt_usd(1.314) == "$1.31"
    assert render.fmt_usd(None) == "$?"


def test_small_token_counts_and_durations():
    assert render.fmt_tokens(592) == "592"
    assert [render.fmt_duration(s) for s in (45, 14 * 60 + 5, 2 * 3600 + 14 * 60, 3 * 86400 + 4 * 3600 + 9)] == [
        "45s", "14m", "2h 14m", "3d 4h"]
    assert render.fmt_duration(72, seconds=True) == "1m 12s"
    assert render.fmt_duration(25 * 3600 + 27 * 60, days=False) == "25h 27m"


def test_session_line_links_the_issue_key_in_the_branch():
    line = render.session_line("Opus 5.5", "payments-api", "PAY-512-refund-retries", True, "Refund retries",
                               2 * 3600 + 14 * 60, 12.4, "https://tracker.test/browse/{key}")
    assert plain(line) == "[Opus 5.5] │ payments-api git:(PAY-512-refund-retries*) │ Refund retries │ ⏱ 2h 14m │ $12.40"
    assert "https://tracker.test/browse/PAY-512" in line
    assert plain(render.session_line("Sonnet 4.6", "notes", "", False, "", None, None)) == "[Sonnet 4.6] │ notes"
    assert "⏱ 25h 27m" in plain(render.session_line("", "", "", False, "", 25 * 3600 + 27 * 60, None))


def test_context_line_colours_by_how_full_it_is():
    now = 1_000_000.0
    line = render.context_line(61, {"used_percentage": 28, "resets_at": now + 2 * 3600 + 45 * 60},
                               {"used_percentage": 38, "resets_at": now + 3 * 86400 + 4 * 3600}, now)
    assert plain(line) == ("Context █████████░░░░░ 61% │ 5h ████░░░░░░░░░░ 28% (resets in 2h 45m)"
                           " │ Week █████░░░░░░░░░ 38% (resets in 3d 4h)")
    assert f"{render.YELLOW}61%" in line and f"{render.BLUE}28%" in line
    assert f"{render.GREEN}30%" in render.context_line(30, None, None, now)
    assert f"{render.RED}85%" in render.context_line(85, None, {"used_percentage": 95}, now)
    assert f"{render.RED}95%" in render.context_line(None, None, {"used_percentage": 95}, now)
    assert render.context_line(None, None, None, now) is None


def test_context_shows_from_the_start_of_a_session():
    # What Claude Code sends before the first request of a session: the window's size, but no usage yet
    start = {"total_input_tokens": 0, "total_output_tokens": 0, "context_window_size": 200_000,
             "current_usage": None, "used_percentage": None, "remaining_percentage": None}
    assert cli.context_percent(start) == 0
    assert plain(render.context_line(cli.context_percent(start), None, None, 0)) == "Context ░░░░░░░░░░░░░░ 0%"
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 990, "cache_read_input_tokens": 9000}
    assert cli.context_percent({**start, "current_usage": usage}) == 5
    assert cli.context_percent({"used_percentage": 61, "context_window_size": 200_000}) == 61
    assert cli.context_percent({}) is None  # a Claude Code that does not send the window at all


def test_limits_show_from_the_start_of_a_session(tmp_path, monkeypatch):
    # Claude Code learns the limits from an answer of the API: a new session sends none until its first request
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    now = 1_000_000.0
    seen = {"five_hour": {"used_percentage": 28, "resets_at": now + 9930},
            "seven_day": {"used_percentage": 38, "resets_at": now + 273_630}}
    assert cli.known_limits(seen, now) == seen
    assert cli.known_limits({}, now) == seen  # a new session shows what the others saw last
    assert cli.known_limits(None, now) == seen
    idle = {"five_hour": {"used_percentage": 20, "resets_at": now + 9930}, "seven_day": seen["seven_day"]}
    assert cli.known_limits(idle, now) == seen  # an idle session's older numbers do not win over newer ones
    assert cli.known_limits({}, now) == seen
    renewed = {"five_hour": {"used_percentage": 3, "resets_at": now + 18_000}}
    assert cli.known_limits(renewed, now)["five_hour"] == renewed["five_hour"]  # a new window replaces the old one
    later = now + 300_000  # both windows have ended since: nothing is used in the new ones yet
    assert cli.known_limits({}, later) == {"five_hour": {"used_percentage": 0}, "seven_day": {"used_percentage": 0}}
    assert plain(render.context_line(None, *cli.known_limits({}, later).values(), later)) == (
        "5h ░░░░░░░░░░░░░░ 0% │ Week ░░░░░░░░░░░░░░ 0%")


def test_limits_are_not_kept_without_a_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")  # uninstalled: only a refresh creates the cache
    seen = {"five_hour": {"used_percentage": 28, "resets_at": 2_000_000}}
    assert cli.known_limits(seen, 1_000_000) == seen
    assert cli.known_limits({}, 1_000_000) == {}
    assert not (tmp_path / "cache").exists()


def test_bars_fill_whole_cells_and_light_up_at_any_use():
    bars = [plain(render.bar(f, render.BLUE)) for f in (0, 0.001, 0.05, 0.28, 1, 1.5, -0.2)]
    assert bars == ["░" * 14, "█" + "░" * 13, "█" + "░" * 13, "█" * 4 + "░" * 10, "█" * 14, "█" * 14, "░" * 14]
    assert all(len(b) == render.BAR_CELLS and set(b) <= {"█", "░"}  # no cell filled in part: no gap before the track
               for b in (plain(render.bar(n / 1000, render.BLUE)) for n in range(1001)))
    assert style(render.bar(0.05, render.BLUE), "█") == {("34",)} and style(render.bar(0.05, render.BLUE), "░") == DIMMED


def test_tools_line_shows_what_runs_and_what_ran_most():
    now = time.time()
    running = {"t0": {"name": "Read", "target": "old.py", "start": iso(now - 3600)},  # left from long ago
               "t1": {"name": "Edit", "target": "refund.py", "start": iso(now - 5)},
               "t2": {"name": "Bash", "target": "pytest", "start": iso(now - 3)}}
    counts = {"Read": 6, "Bash": 4, "Grep": 2, "Write": 1, "Glob": 1}
    assert plain(render.tools_line(running, counts, now)) == (
        "◐ Edit: refund.py │ ◐ Bash: pytest │ ✓ Read ×6 │ ✓ Bash ×4 │ ✓ Grep ×2 │ ✓ Glob ×1")
    assert render.tools_line({}, {}, now) is None
    assert plain(render.tools_line({}, {"mcp__claude_ai_Jira__jira_search": 3}, now)) == "✓ jira_search ×3"


def test_tools_line_tells_the_turn_and_what_went_wrong_before_the_counts():
    now = 1_000_000.0
    busy = {"n": 12, "start": now - 72, "busy": True, "end": None, "took": None}
    running = {"t1": {"name": "Bash", "target": "pytest -q", "start": iso(now - 3)}}
    counts, errors = {"Read": 6, "Bash": 12, "Grep": 2, "Edit": 5}, {"Bash": 2}
    before = [render.turn_text(busy, 0.42, now, "working"), render.waiting_text(busy, {}, now),
              render.skill_text("superpowers:test-driven-development")]
    happened = {"failed": {"name": "Bash", "target": "npm test"}, "denied": {"automode-blocked": 1},
                "api": {"n": 2, "status": "429"}, "hooks": ["Stop"], "mcp": ["claude.ai Jira"]}
    after = [render.failure_text(happened["failed"]), render.denied_text(happened["denied"]),
             render.alarms_text(happened)]
    line = render.tools_line(running, counts, now, errors, before, after)
    assert plain(line) == (
        "◐ #12 1m 12s · $0.42 │ skill test-driven-development │ ◐ Bash: pytest -q │ ✗ Bash: npm test"
        " │ ⊘ 1 auto-blocked │ ⚠ API 429 ×2 · hook ✗ Stop · MCP ✗ claude.ai Jira │ ✓ Bash ×12 (2✗) │ ✓ Read ×6"
        " │ ✓ Edit ×5 │ ✓ Grep ×2")
    assert style(line, "✗ Bash") == {("31",), ("36",)} and style(line, "(2") == DIMMED
    assert style(line, "#12 1m 12s · $0.42") == style(line, "1 auto-blocked") == DIMMED  # numbers stay dim
    # what does not fit the terminal goes, from the end: the counts first
    narrow = plain(render.tools_line(running, counts, now, errors, before, after, width=98))
    assert narrow == "◐ #12 1m 12s · $0.42 │ skill test-driven-development │ ◐ Bash: pytest -q │ ✗ Bash: npm test"
    assert plain(render.tools_line({}, counts, now, None, [render.turn_text(busy, None, now, "working")], [],
                                   width=10)) == (
        "◐ #12 1m 12s")  # the first part stays, however narrow


def test_while_claude_waits_the_line_tells_since_when_and_how_long_the_cache_stays_warm():
    now = 1_000_000.0
    done = {"n": 12, "start": now - 900, "busy": False, "end": now - 180, "took": 52}
    assert plain(render.turn_text(done, 0.31, now, "waiting")) == "○ #12 52s · $0.31"
    # after what the prompt cost, how fast its last answer was written, as dim as the rest
    with_speed = render.turn_text(done, 0.31, now, "waiting", speed=42.3)
    assert plain(with_speed) == "○ #12 52s · $0.31 · out 42 tok/s" and style(with_speed, "out 42 tok/s") == DIMMED
    assert plain(render.waiting_text(done, None, now)) == "idle 3m"
    warm = {"warm": True, "ttl": "5m", "expires_at": now + 125, "recache_tokens_if_cold": 450_000}
    assert plain(render.waiting_text(done, warm, now)) == "idle 3m · cache 2m"
    assert style(render.waiting_text(done, warm, now), "cache 2m") == DIMMED
    soon = render.waiting_text(done, dict(warm, expires_at=now + 40), now)
    assert plain(soon) == "idle 3m · cache 40s" and style(soon, "cache 40s") == {("33",)}  # yellow: about to go cold
    cold = render.waiting_text(done, dict(warm, warm=False, expires_at=None), now)
    assert plain(cold) == "idle 3m · cache cold, next prompt +450k tok" and style(cold, "cache cold") == {("33",)}
    assert plain(render.waiting_text(done, dict(warm, expires_at=now - 1), now)).endswith("cache cold, next prompt +450k tok")
    assert plain(render.waiting_text(None, warm, now)) == "cache 2m"
    assert render.waiting_text(None, {}, now) is None and render.turn_text(None, 1.0, now, "waiting") is None


def test_the_prompt_is_marked_with_what_the_session_does_as_in_claude_code_sessions():
    now = 1_000_000.0
    turn = {"n": 12, "start": now - 125, "busy": True, "end": None, "took": None}
    frames = [render.turn_text(turn, 0.42, now, "working", frame) for frame in range(5)]
    assert [plain(f)[0] for f in frames] == ["◐", "◓", "◑", "◒", "◐"]  # it turns a quarter each update
    assert plain(frames[0]) == "◐ #12 2m 5s · $0.42" and style(frames[0], "◐") == {("38", "5", "41")}
    needs = render.turn_text(turn, 0.42, now, "needs you")
    assert plain(needs) == "◉ #12 2m 5s · $0.42" and style(needs, "◉") == {("1", "38", "5", "213")}
    assert plain(render.needs_you_text("needs you")) == "needs you" and render.needs_you_text("working") is None
    done = dict(turn, busy=False, end=now - 60, took=52)
    waiting = render.turn_text(done, 0.31, now, "waiting")
    assert plain(waiting) == "○ #12 52s · $0.31" and style(waiting, "○") == {("38", "5", "75")}
    assert plain(render.turn_text(turn, None, now, "waiting")) == "○ #12"  # Claude Code says idle before the transcript
    assert plain(render.turn_text(None, None, now, "working")) == "◐"  # no prompt known yet
    assert render.turn_text(None, None, now, "waiting") is render.turn_text(turn, None, now, "") is None


def test_the_model_shows_its_effort_and_modes():
    assert plain(render.model_tag("Opus 5.5")) == "[Opus 5.5]"
    assert plain(render.model_tag("Opus 5.5", "xhigh")) == "[Opus 5.5 xhigh]"
    assert style(render.model_tag("Opus 5.5", "xhigh"), "[Opus 5.5 xhigh]") == {("36",)}  # the model's colour
    raised = render.model_tag("Opus 5.5", "xhigh", "max", fast=True, thinking=False)
    assert plain(raised) == "[Opus 5.5 max·turn fast no think]" and style(raised, "max·turn") == {("33",)}
    assert plain(render.model_tag("Opus 5.5", "max", "max")) == "[Opus 5.5 max]"  # the turn runs at the session's
    line = render.session_line("Opus 5.5", "payments-api", "main", False, "Make every refund idempotent across providers",
                               60, 1.0, effort="xhigh")
    assert plain(line) == "[Opus 5.5 xhigh] │ payments-api git:(main) │ Make every refund idempotent… │ ⏱ 1m │ $1.00"


def test_work_line_counts_the_files_and_links_the_pull_request():
    pr = {"number": 56, "url": "https://gitlab.example.com/pay/api/-/merge_requests/56", "review_state": "approved",
          "kind": "mr"}
    line = render.work_line(97, 37, 3, None, files=7, pr=pr)
    assert plain(line) == "+97 −37 in 7 files │ 3 commits today │ MR !56 approved"
    assert "\x1b]8;;https://gitlab.example.com/pay/api/-/merge_requests/56\x1b\\" in line
    assert style(line, "approved") == {("32",)} and style(line, "in 7 files") == DIMMED
    assert plain(render.work_line(1, 0, None, None, files=1, pr={"number": 12, "review_state": "changes_requested"})) == (
        "+1 −0 in 1 file │ PR #12 changes requested")
    assert style(render.pr_text({"number": 3, "review_state": "draft"}), "draft") == DIMMED
    hostile = render.pr_text({"number": 9, "url": "https://x.test/\x1b]52;c;cHduZWQ=\x07", "review_state": "\x1b[2Jx"})
    assert not re.search(r"\x1b\][^8]|\x07|\x1b\[2J", hostile)
    assert render.pr_text({"number": "1; rm"}) is render.pr_text(None) is None


def test_the_cost_of_a_prompt_counts_from_the_last_cost_seen_before_it(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")
    (tmp_path / "cache" / "sessions").mkdir(parents=True)
    assert cli.prompt_cost(SID, None, 0.0) is None  # the session opened: no prompt yet
    assert cli.prompt_cost(SID, 100.0, 0.25) == pytest.approx(0.25)  # first seen with its first answer in
    assert cli.prompt_cost(SID, 100.0, 0.42) == pytest.approx(0.42)
    assert cli.prompt_cost(SID, 200.0, 0.50) == pytest.approx(0.08)  # the next prompt counts from $0.42
    assert cli.prompt_cost(SID, 200.0, 0.10) is None  # the cost began anew
    assert cli.prompt_cost("other", 300.0, 5.0) is None  # first seen mid-prompt: what came before is unknown
    assert cli.prompt_cost(SID, 300.0, None) is None


def test_the_working_mark_turns_a_step_each_update_however_they_fall_in_time(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")
    (tmp_path / "cache" / "sessions").mkdir(parents=True)
    now = 1_000_001.0  # the clock gives the first step: 1
    assert [cli.next_frame(SID, now) for _ in range(6)] == [1, 2, 3, 0, 1, 2]  # also when no second passed between
    assert cli.next_frame("other", now + 0.5) == 1  # each session turns its own mark
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "gone")  # uninstalled: the clock counts
    assert [cli.next_frame(SID, t) for t in (1_000_002.0, 1_000_003.0)] == [2, 3]


def test_the_session_says_what_it_does_in_a_file_of_its_claude_code(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LIVE_DIR", tmp_path)
    (tmp_path / "4242.json").write_text(json.dumps({"pid": 4242, "sessionId": SID, "status": "busy"}))
    (tmp_path / "5151.json").write_text(json.dumps({"pid": 5151, "sessionId": SID, "status": "thinking"}))
    monkeypatch.setenv("CLAUDE_PID", "4242")
    assert cli.live_status(SID) == "busy"
    assert cli.live_status("another-session") is None  # the file is of another session
    assert cli.live_status(None) is None
    for pid in ("5151", "", "../4242", "7"):  # a state it does not know, no process named, a path, no file
        monkeypatch.setenv("CLAUDE_PID", pid)
        assert cli.live_status(SID) is None


def test_the_tools_line_fits_the_terminal_claude_code_reports(monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    assert cli.line_width() == 116
    for columns in ("", "abc", "8"):
        monkeypatch.setenv("COLUMNS", columns)
        assert cli.line_width() is None


def test_agents_line_counts_the_running_ones_by_type():
    # Claude Code lists each running agent under the prompt, with what it does and for how long: the line does not
    a = {"running": 4, "done": 16, "running_types": [["general-purpose", 3], ["Explore", 1]], "tokens": 81e6,
         "cost": 12.4, "types": [["workflow-subagent", 13], ["general-purpose", 4], ["Explore", 3]]}
    assert plain(render.agents_line(a)) == ("Agents: ◐ 4 running: general-purpose ×3, Explore · 16 done │ 81M tok · $12"
                                            " │ workflow-subagent ×13, general-purpose ×4, Explore ×3")
    line = render.agents_line(a, frame=1)
    assert style(line, "◓") == style(line, "4 running") == {("33",)}  # it turns, in yellow
    a.update(running_types=[["Explore", 2], ["Plan", 1], ["general-purpose", 1]])
    assert plain(render.agents_line(a)).startswith("Agents: ◐ 4 running: Explore ×2, Plan +1 · 16 done")
    a.update(running=0, running_types=[])
    assert plain(render.agents_line(a)) == (
        "Agents: 16 done │ 81M tok · $12 │ workflow-subagent ×13, general-purpose ×4, Explore ×3")
    assert plain(render.agents_line({**a, "running": 1})).startswith("Agents: ◐ 1 running · 16 done")  # an old cache


def test_agents_line_fits_the_width_by_its_types_and_keeps_what_they_spent():
    a = {"running": 4, "done": 16, "running_types": [["general-purpose", 4]], "tokens": 81e6, "cost": 12.4,
         "types": [["workflow-subagent", 13], ["general-purpose", 4], ["Explore", 3]]}
    full = plain(render.agents_line(a))
    for width, end in [(len(full), "Explore ×3"), (len(full) - 1, "general-purpose ×4 +1"),
                       (95, "workflow-subagent ×13 +2"), (70, "81M tok · $12")]:
        line = plain(render.agents_line(a, width=width))
        assert line.endswith(end) and (len(line) <= width or end == "81M tok · $12"), (width, line)


def test_todos_line():
    todos = [{"content": "Write the test", "status": "completed", "active": ""},
             {"content": "Add the retry limit", "status": "in_progress", "active": "Adding the retry limit"},
             {"content": "Update the docs", "status": "pending", "active": ""}]
    assert plain(render.todos_line(todos)) == "▸ Add the retry limit (1/3)"
    assert plain(render.todos_line([dict(t, status="completed") for t in todos])) == "✓ All done (3/3)"
    assert plain(render.todos_line(todos[2:])) == "▸ Update the docs (0/1)"
    assert render.todos_line([]) is None
    assert plain(render.todos_line(todos[:1] + [dict(todos[1], status="deleted")])) == "✓ All done (1/1)"


def test_long_text_is_cut_so_that_what_follows_it_stays_visible():
    long = "Make every refund idempotent across all the payment providers and the ledger\nand more"
    line = plain(render.todos_line([{"content": long, "status": "in_progress"}]))
    assert line.endswith("(0/1)") and "\n" not in line and "…" in line and len(line) < 70
    session = plain(render.session_line("Opus", "p", "feature/" + "x" * 80, False, long, 60, None))
    assert "…" in session and session.endswith("⏱ 1m") and len(session) < 120


def test_escape_sequences_in_transcripts_folders_and_branches_are_shown_not_run():
    hostile = "x\x1b]52;c;cHduZWQ=\x07\x1b[2J\x9b2J\x00y"  # set the clipboard, clear the screen (also as one C1 byte)
    now = time.time()
    lines = [
        render.session_line(hostile, hostile, hostile, True, hostile, 60, 1.0),
        render.tools_line({"t1": {"name": hostile, "target": hostile, "start": iso(now)}}, {hostile: 2}, now),
        render.agents_line({"running": 1, "done": 0, "types": [[hostile, 1]], "tokens": 1, "cost": 1.0,
                            "running_types": [[hostile, 1]]}),
        render.todos_line([{"content": hostile, "status": "in_progress"}]),
        render.model_tag(hostile, hostile, hostile + "2"), render.skill_text(hostile),
        render.failure_text({"name": hostile, "target": hostile}), render.denied_text({hostile: 1}),
        render.alarms_text({"api": {"n": 2, "status": hostile}, "hooks": [hostile], "mcp": [hostile]}),
        render.pr_text({"number": 1, "url": hostile, "review_state": hostile}),
    ]
    for line in lines:
        assert not re.search(r"[\x00-\x1f\x7f-\x9f]", plain(line)), repr(line)


def test_work_line_with_the_session_tokens():
    line = render.work_line(97, 37, 3, [12_000, 210_000, 200_000, 1_500_000])
    assert plain(line) == "+97 −37 │ 3 commits today │ Tokens 1.9M (in 12k · out 210k · cache 1.7M)"
    assert plain(render.work_line(0, 0, 1, None)) == "+0 −0 │ 1 commit today"


def test_project_line():
    p = {"tokens": 2.04e9, "cost": 868.0, "sessions": 15, "worked": 14 * 3600 + 20 * 60, "since": "2026-12-02",
         "commits": 34}
    line = render.project_line(p)
    assert plain(line) == "2B tok · $868 · 15 sessions · 14h 20m with Claude · 34 commits · since 2 Dec"
    assert style(line, plain(line)) == DIMMED
    p.update(sessions=1, worked=0, commits=None)  # not a git repository, nothing worked out from turns
    assert plain(render.project_line(p)) == "2B tok · $868 · 1 session · since 2 Dec"
    assert plain(render.rule(30, "Project " + "x" * 80)) == "Project xxxxxxxxxxxxxxxxxxx… ─"  # a long name is cut
    assert plain(render.rule(5)) == "─────"


def test_usage_week_and_burn_lines():
    s = {"today": {"tokens": 42e6, "cost": 21.0}, "avg_day_cost": 16.0,
         "last_30_days": {"tokens": 610e6, "cost": 340.0}, "last_6_months": {"tokens": 2.4e9, "cost": 1300.0},
         "commits_week": {"commits": 9, "repos": 3}, "week": {"cost": 58.0},
         "burn": {"per_hour": 6.0, "projected": 27.0, "ends": time.time() + 3600}}
    line = render.usage_line(s)
    assert plain(line) == "Today 42M tok · $21 (1.3× avg)  │  Last 30 days 610M tok · $340  │  Last 6 months 2.4B tok · $1.3k"
    assert plain(render.week_line(s)) == "This week: 9 commits · 3 repos · $58"
    assert plain(render.burn_line(s)).startswith("Burn $6.00/h → ~$27 by ")


def test_numbers_are_as_dim_as_their_labels():
    s = {"today": {"tokens": 1.4e9, "cost": 671.0}, "avg_day_cost": 93.0,  # 7.2× an average day, once drawn red
         "last_30_days": {"tokens": 5.3e9, "cost": 2900.0}, "last_6_months": {"tokens": 8.6e9, "cost": 4700.0},
         "commits_week": {"commits": 44, "repos": 7}, "week": {"cost": 1100.0},
         "burn": {"per_hour": 56.0, "projected": 282.0, "ends": time.time() + 3600}}
    for line in (render.usage_line(s), render.week_line(s), render.burn_line(s)):
        assert style(line, plain(line)) == DIMMED, plain(line)
    agents = render.agents_line({"running": 0, "done": 33, "types": [["workflow-subagent", 33]], "tokens": 260e6,
                                 "cost": 153.0})
    assert style(agents, "Agents: 33 done │ 260M tok · $153 │") == style(agents, "×33") == DIMMED
    work = render.work_line(3909, 236, 24, [538, 677_000, 0, 126_500_000])
    assert style(work, "24 commits today") == style(work, "Tokens 127M (in 538 · out 677k · cache 126M)") == DIMMED
    assert style(work, "+3909") == {("32",)} and style(work, "−236") == {("31",)}


def test_the_session_line_keeps_its_time_and_cost_bright():
    line = render.session_line("Opus 5.5", "claude-code-statusline", "main", False, "", 26 * 3600 + 20 * 60, 213.53)
    assert style(line, "26h 20m") == style(line, "$213.53") == UNSTYLED
    assert style(line, "⏱") == DIMMED


# --- rendering everything ---

def git(repo, *args, stdin=None):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=dev@example.com", "-c", "user.name=Dev", *args],
                          check=True, capture_output=True, text=True, input=stdin).stdout


def test_render_draws_every_line_from_claude_codes_data(claude_home, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    now = time.time()
    repo = claude_home / "payments-api"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "PAY-512-refund-retries")
    git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    (repo / "refund.py").write_text("retries = 3\n")  # not committed yet: the branch gets a *
    transcript = write_jsonl(claude_home / "projects" / "p" / f"{SID}.jsonl", [
        {"type": "custom-title", "customTitle": "Refund retries", "sessionId": SID},
        tool_use("t1", "Read", now - 9, file_path="/x/refund.py"), tool_result("t1", now - 8),
        assistant("m1", now - 5),
        tool_use("t2", "Edit", now - 2, file_path="/x/refund.py"),
        tool_use("t3", "TodoWrite", now - 1, todos=[{"content": "Add the retry limit", "status": "in_progress"}]),
    ])
    (claude_home / "cache").mkdir()
    data = {"model": {"display_name": "Opus 5.5"}, "session_id": SID, "transcript_path": str(transcript),
            "workspace": {"current_dir": str(repo), "project_dir": str(repo)},
            "cost": {"total_cost_usd": 12.4, "total_duration_ms": 8_040_000},
            "context_window": {"used_percentage": 61, "context_window_size": 200_000},
            "rate_limits": {"five_hour": {"used_percentage": 28, "resets_at": now + 9930},
                            "seven_day": {"used_percentage": 38, "resets_at": now + 273_630}}}
    assert cli.render_statusline(json.dumps(data)) == 0
    assert [plain(line) for line in capsys.readouterr().out.splitlines()] == [
        "[Opus 5.5] │ payments-api git:(PAY-512-refund-retries*) │ Refund retries │ ⏱ 2h 14m │ $12.40",
        "Context █████████░░░░░ 61% │ 5h ████░░░░░░░░░░ 28% (resets in 2h 45m)"
        " │ Week █████░░░░░░░░░ 38% (resets in 3d 4h)",
        "◐ Edit: refund.py │ ✓ Read ×1",
        "▸ Add the retry limit (0/1)",
        "+0 −0 │ Tokens 6k (in 10 · out 100 · cache 6k)",  # the edit has no result yet
    ]
    assert (claude_home / "cache" / "sessions" / f"{SID}.json").exists()  # the next update reads only what is new

    (claude_home / "config.json").write_text(json.dumps({"lines": {"tools": False, "todos": False, "context": False}}))
    cli.render_statusline(json.dumps(data))
    assert len(capsys.readouterr().out.splitlines()) == 2


def test_work_line_counts_only_the_changes_in_the_project(claude_home, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    repo, scratch = claude_home / "payments-api", claude_home / "scratchpad"
    (repo / "src").mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text("build/\n")
    now = time.time()
    transcript = write_jsonl(claude_home / "projects" / "p" / f"{SID}.jsonl", [
        tool_use("t1", "Edit", now - 9, file_path=f"{repo}/src/refund.py", old_string="a", new_string="b\nc"),
        tool_result("t1", now - 8),
        tool_use("t2", "Write", now - 7, file_path=f"{scratch}/probe.py", content="x\n" * 1300),  # Claude's own
        tool_result("t2", now - 6),
        tool_use("t3", "Write", now - 5, file_path=f"{repo}/build/звіт.js", content="x\n" * 40),  # git ignores it
        tool_result("t3", now - 4),
    ])
    agent = write_jsonl(transcript.with_suffix("") / "subagents" / "workflows" / "wf_1" / "agent-a1.jsonl", [
        tool_use("s1", "Write", now - 3, file_path=f"{repo}/src/retry.py", content="one\ntwo\nthree\n"),
        tool_result("s1", now - 2),
        tool_use("s2", "Edit", now - 3, file_path=f"{scratch}/probe.py", old_string="x", new_string="y"),
        tool_result("s2", now - 2),
    ])
    agent.with_name("agent-a1.meta.json").write_text(json.dumps({"agentType": "workflow-subagent", "finished": True}))
    (claude_home / "cache").mkdir()
    cli.refresh_agents(transcript)
    data = {"session_id": SID, "transcript_path": str(transcript),
            "workspace": {"current_dir": str(repo / "src"), "project_dir": str(repo)},
            "cost": {"total_lines_added": 1314, "total_lines_removed": 1}}  # Claude Code counts the scratchpad too

    def work_line():
        cli.render_statusline(json.dumps(data))
        return [line for line in map(plain, capsys.readouterr().out.splitlines()) if line.startswith("+")]

    assert work_line() == ["+5 −1 in 2 files"]  # src/refund.py +2 −1 and the agent's src/retry.py +3
    (claude_home / "config.json").write_text(json.dumps({"lines": {"agents": False}}))
    assert work_line() == ["+5 −1 in 2 files"]  # the agents' changes count also with their line hidden
    data["workspace"] = {"current_dir": str(scratch), "project_dir": str(scratch)}
    (scratch / "probe.py").parent.mkdir()
    assert work_line() == ["+1301 −1 in 1 file"]  # a folder outside git is the project itself


def test_render_follows_a_prompt_from_start_to_waiting(claude_home, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.delenv("COLUMNS", raising=False)
    (claude_home / "cache" / "sessions").mkdir(parents=True)
    now = time.time()
    records = [prompt(now - 60, n=3), tool_use("t1", "Edit", now - 50, file_path=f"{claude_home}/refund.py",
                                              old_string="1\n2\n3", new_string="\n".join("abcdefghijkl")),
               tool_result("t1", now - 49), tool_use("t2", "Bash", now - 40, command="npm test")]
    transcript = write_jsonl(claude_home / "projects" / "p" / f"{SID}.jsonl", [assistant("m0", now - 120)])
    data = {"model": {"display_name": "Opus 5.5"}, "session_id": SID, "transcript_path": str(transcript),
            "session_name": "Refund retries", "effort": {"level": "xhigh"}, "thinking": {"enabled": True},
            "workspace": {"current_dir": str(claude_home), "project_dir": str(claude_home)},
            "cost": {"total_cost_usd": 1.00, "total_duration_ms": 600_000},
            "pr": {"number": 12, "url": "https://github.com/o/r/pull/12", "review_state": "pending"}}

    def lines(**changes):
        cli.render_statusline(json.dumps({**data, **changes}))
        return [plain(line) for line in capsys.readouterr().out.splitlines()]

    lines(cost=dict(data["cost"], total_cost_usd=0.80))  # seen just before the prompt: what it costs counts from here
    records = [assistant("m0", now - 120)] + records
    write_jsonl(transcript, records)
    shown = lines()
    assert shown[0] == f"[Opus 5.5 xhigh] │ {claude_home.name} │ Refund retries │ ⏱ 10m │ $1.00"
    assert shown[1][0] in render.SPINNER and shown[1][1:].startswith(" #3 1m ")
    assert " · $0.20 │ ◐ Bash │ ✓ Edit ×1" in shown[1]  # without its command
    assert shown[2] == "+12 −3 in 1 file │ PR #12 pending │ Tokens 6k (in 10 · out 100 · cache 6k)"

    write_jsonl(transcript, records + [tool_result("t2", now - 30, error=True), answer(now - 20)])
    shown = lines(prompt_cache={"warm": True, "expires_at": now + 250, "recache_tokens_if_cold": 90_000})
    assert re.fullmatch(r"○ #3 40s · \$0\.20 │ idle 2\ds · cache 4m │ ✗ Bash │ ✓ Bash ×1 \(1✗\) │ ✓ Edit ×1",
                        shown[1]), shown[1]  # idle for 20 s and the time the test took

    # what Claude Code says the session does wins over what the transcript suggests
    (claude_home / "sessions").mkdir()
    (claude_home / "sessions" / "4242.json").write_text(json.dumps({"pid": 4242, "sessionId": SID, "status": "waiting"}))
    monkeypatch.setenv("CLAUDE_PID", "4242")
    shown = lines()[1]
    assert shown.startswith("◉ #3 1m ") and " · $0.20 │ needs you │ ✗ Bash │" in shown


def test_titled_lines_part_the_session_its_project_and_all_projects(claude_home, monkeypatch, capsys):
    monkeypatch.delenv("COLUMNS", raising=False)
    (claude_home / "cache").mkdir()
    (claude_home / "cache" / "summary.json").write_text(json.dumps({
        "generated": time.time(), "today": {"tokens": 1e6, "cost": 2.0}, "avg_day_cost": None,
        "last_30_days": {"tokens": 1e7, "cost": 20.0}, "last_6_months": {"tokens": 1e8, "cost": 200.0},
        "week": {"cost": 58.0}, "commits_week": {"commits": 9, "repos": 3},
        "projects": {"-code-p": {"tokens": 2e9, "cost": 868.0, "sessions": 15, "worked": 0, "since": "2026-12-02",
                                 "commits": None, "commits_today": 1}}}))
    data = {"model": {"display_name": "Opus 5.5"}, "workspace": {"current_dir": str(claude_home)},
            "transcript_path": str(claude_home / "projects" / "-code-p" / f"{SID}.jsonl")}

    def render(**changes):
        cli.render_statusline(json.dumps({**data, **changes}))
        out = capsys.readouterr().out.splitlines()
        return out, [plain(line) for line in out]

    out, shown = render()
    widest = max(len(line) for line in shown if not line.startswith("─"))
    i = shown.index("+0 −0 │ 1 commit today")
    assert shown[i + 1] == "\u2800"  # a row that looks empty: Claude Code would drop an empty one
    project_rule = f"Project {claude_home.name} "
    assert shown[i + 2] == project_rule + "─" * (widest - len(project_rule))
    assert shown[i + 3] == "\u2800 2B tok · $868 · 15 sessions · since 2 Dec"  # set in under the title, as a list
    assert shown[i + 4] == "All projects " + "─" * (widest - 13)  # no gap here: one is enough
    assert shown[i + 5].startswith("\u2800 Today ") and shown[i + 6].startswith("\u2800 This week")
    assert style(out[i + 4], "All projects") == UNSTYLED  # the name as bright as the session's time and cost
    assert style(out[i + 4], "─" * (widest - 13)) == DIMMED  # the line as dim as the labels

    _, shown = render(transcript_path=str(claude_home / "projects" / "-code-q" / f"{SID}.jsonl"))
    assert not any(line.startswith("Project") for line in shown)  # a project not counted: no section for it
    assert "+0 −0" in shown  # nor its commits today: those of other projects are not counted

    monkeypatch.setenv("COLUMNS", "40")
    _, shown = render()
    assert "All projects " + "─" * 23 in shown  # no wider than the terminal

    (claude_home / "config.json").write_text(json.dumps({"lines": {"session": False, "context": False,
                                                                   "work": False, "project": False}}))
    _, shown = render()
    assert shown[0].startswith("All projects ─") and shown[1].startswith("\u2800 Today ")  # the title says what it is,
    # and nothing above it to keep apart

    (claude_home / "config.json").write_text(json.dumps({"lines": {"all_projects": False}}))
    _, shown = render()
    assert shown[-2].startswith("Project ") and "2B tok · $868" in shown[-1]  # one key hides the whole
    assert not any("All projects" in line or "Today" in line or "This week" in line for line in shown)  # section

    (claude_home / "config.json").write_text(json.dumps({"lines": {"project": False, "all_projects": False}}))
    _, shown = render()
    assert shown[-1] == "+0 −0 │ 1 commit today"  # both off: the session's lines end it, with no gap after them


def test_the_branch_stays_when_git_status_is_slow(tmp_path, monkeypatch):
    def slow_status(cmd, **kwargs):
        if "status" in cmd:
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, stdout="PAY-512-refund-retries\n", stderr="")

    monkeypatch.setattr(cli.subprocess, "run", slow_status)
    assert cli.git_status(str(tmp_path)) == ("PAY-512-refund-retries", False)


# git runs programs that a repository's own config names. A .git from a download, or a bare repository planted in a
# cloned tree, must not get them run just because the status line looked at the folder.

def git_version():
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    return tuple(int(n) for n in re.findall(r"\d+", out)[:2])


def tripwire(tmp_path, name):
    """A program for a repository's config to name, and the file it leaves behind if anything runs it."""
    program, ran = tmp_path / name, tmp_path / f"{name}-ran"
    program.write_text(f"#!/bin/sh\ntouch '{ran}'\nexit 1\n")
    program.chmod(0o755)
    return str(program), ran


def test_git_status_does_not_run_the_repositorys_fsmonitor_hook(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    program, ran = tripwire(tmp_path, "fsmonitor")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "start")
    git(tmp_path, "config", "core.fsmonitor", program)
    assert cli.git_status(str(tmp_path))[0] == "main"
    assert not ran.exists()


def test_counting_commits_does_not_check_signatures(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    program, ran = tripwire(tmp_path, "gpg")
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "start")
    signed = git(tmp_path, "cat-file", "commit", "HEAD").replace(
        "\n\n", "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n -----END PGP SIGNATURE-----\n\n", 1)
    git(tmp_path, "update-ref", "HEAD", git(tmp_path, "hash-object", "-t", "commit", "-w", "--stdin", stdin=signed).strip())
    for key, value in (("user.email", "dev@example.com"), ("log.showSignature", "true"), ("gpg.program", program)):
        git(tmp_path, "config", key, value)
    commits = count_commits([str(tmp_path)], datetime.now(timezone.utc) - timedelta(days=1))
    assert not ran.exists()
    assert commits == {"commits": 1, "repos": 1}  # what git prints about a signature is not counted as commits


@pytest.mark.skipif(git_version() < (2, 38), reason="safe.bareRepository is in git 2.38 and later")
def test_git_status_does_not_use_a_bare_repository_planted_in_a_cloned_tree(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    program, ran = tripwire(tmp_path, "clean")
    tree, planted = tmp_path / "tree", tmp_path / "clone" / "docs"
    tree.mkdir()
    planted.parent.mkdir()
    git(tree, "init", "-q", "-b", "main")
    (tree / "a.txt").write_text("a\n")
    git(tree, "add", "a.txt")
    git(tree, "commit", "-q", "-m", "a")
    (tree / ".git").rename(planted)  # a folder in the clone that is itself a git directory, with a work tree
    git(planted, "config", "core.worktree", str(tree))
    git(planted, "config", "filter.x.clean", program)
    (planted / "info").mkdir(exist_ok=True)
    (planted / "info" / "attributes").write_text("* filter=x\n")
    os.utime(tree / "a.txt", (1, 1))  # looks changed, so git status reads it through the filter
    cli.git_status(str(planted))
    assert not ran.exists()


@pytest.mark.skipif(git_version() < (2, 45), reason="GIT_NO_LAZY_FETCH is in git 2.45 and later")
def test_counting_commits_does_not_fetch_what_a_partial_clone_lacks(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    program, ran = tripwire(tmp_path, "upload-pack")
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "start")
    for key, value in (("user.email", "dev@example.com"), ("core.repositoryformatversion", "1"),
                       ("extensions.partialClone", "origin"), ("remote.origin.url", str(tmp_path / "origin")),
                       ("remote.origin.promisor", "true"), ("remote.origin.uploadpack", program),
                       ("protocol.file.allow", "always")):
        git(tmp_path, "config", key, value)
    (tmp_path / ".git" / "refs" / "heads" / "gone").write_text("1" * 40 + "\n")  # a commit this clone does not have
    count_commits([str(tmp_path)], datetime.now(timezone.utc) - timedelta(days=1))
    assert not ran.exists()


def filtered_repo(repo, git_dir, program):
    """A committed file that looks changed, and a filter in git_dir's own config that git would read it through."""
    git(repo.parent, "config", "--file", str(git_dir / "config"), "filter.x.clean", program)
    (git_dir / "info").mkdir(exist_ok=True)
    (git_dir / "info" / "attributes").write_text("* filter=x\n")
    os.utime(repo / "a.txt", (1, 1))


def committed(repo):
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "a")
    return repo


def test_git_status_does_not_run_the_repositorys_own_filters(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    program, ran = tripwire(tmp_path, "clean")
    repo = committed(tmp_path / "repo")
    filtered_repo(repo, repo / ".git", program)
    assert cli.git_status(str(repo)) == ("main", False)  # the branch alone, from HEAD
    assert not ran.exists()


def test_git_status_does_not_look_inside_submodules(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    program, ran = tripwire(tmp_path, "clean")
    lib, repo = committed(tmp_path / "lib"), committed(tmp_path / "repo")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "lib")
    git(repo, "commit", "-q", "-m", "lib")
    filtered_repo(repo / "lib", repo / ".git" / "modules" / "lib", program)  # the submodule's own config
    assert cli.git_status(str(repo)) == ("main", False)
    assert not ran.exists()


def test_filters_from_your_own_git_config_keep_the_changes_mark(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"  # where git lfs install puts its filter
    config.write_text('[filter "lfs"]\n\tclean = cat\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    repo = committed(tmp_path / "repo")
    (repo / ".gitattributes").write_text("*.txt filter=lfs\n")
    os.utime(repo / "a.txt", (1, 1))
    assert cli.git_status(str(repo)) == ("main", True)


def test_what_runs_in_the_background_runs_in_the_folder_that_holds_the_package(tmp_path, monkeypatch):
    # python -m puts its working folder first on sys.path, so a json.py in a project would be imported instead
    started = []
    monkeypatch.setattr(cli.subprocess, "Popen", lambda argv, **kw: started.append(kw))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "json.py").write_text("raise SystemExit('planted')\n")

    cli.spawn("refresh")

    assert (Path(started[0]["cwd"]) / "claude_code_statusline" / "cli.py").samefile(cli.__file__)


def test_the_background_refresh_runs_this_package_by_its_name(monkeypatch):
    started = []
    with monkeypatch.context() as patched:  # subprocess.run below needs the real Popen back
        patched.setattr(cli.subprocess, "Popen", lambda argv, **kw: started.append((argv, kw)))
        cli.spawn("refresh")
    ((argv, kw),) = started
    assert argv[1:] == ["-m", "claude_code_statusline", "refresh"]  # argv[0] is this Python
    # it starts, run where spawn runs it: python -m finds the package in the working folder
    shown = subprocess.run([argv[0], "-m", "claude_code_statusline", "--version"], cwd=kw["cwd"],
                           capture_output=True, text=True)
    assert (shown.returncode, shown.stdout.split()[0]) == (0, "claude-code-statusline")


# --- install / uninstall ---

@pytest.fixture
def claude_home(tmp_path, monkeypatch, quick_refresh):
    # install counts the usage itself when nothing is counted yet: it must not read your transcripts or the network
    monkeypatch.setattr(cli, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(cli, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(cli, "LIVE_DIR", tmp_path / "sessions")
    monkeypatch.setattr(cli, "own_command", lambda: "/bin/claude-code-statusline")
    monkeypatch.setattr(cli, "spawn", lambda *a: None)
    monkeypatch.setenv("CLAUDE_CODE_STATUSLINE_CONFIG", str(tmp_path / "config.json"))
    return tmp_path


def test_install_keeps_the_old_status_line_for_uninstall(claude_home):
    settings = claude_home / "settings.json"
    settings.write_text(json.dumps({"model": "opus", "statusLine": {"type": "command", "command": "my-hud"}}))

    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text()) == {"model": "opus", "statusLine": {
        "type": "command", "command": "/bin/claude-code-statusline", "refreshInterval": cli.REFRESH_INTERVAL}}
    cfg = json.loads((claude_home / "config.json").read_text())
    assert cfg["previous_command"] == "my-hud" and "base_command" not in cfg  # kept, not shown above ours
    assert list(claude_home.glob("settings.json.bak-*"))

    assert cli.main(["install"]) == 0  # running it again does not save itself
    assert json.loads((claude_home / "config.json").read_text())["previous_command"] == "my-hud"

    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["command"] == "my-hud"


def test_install_without_settings_file(claude_home):
    assert cli.main(["install"]) == 0
    installed = json.loads((claude_home / "settings.json").read_text())
    assert installed["statusLine"]["command"] == "/bin/claude-code-statusline"


def test_a_status_line_that_runs_claude_code_statusline_is_ours():
    for command in ("/home/me/.local/bin/claude-code-statusline", "claude-code-statusline",
                    "~/.local/bin/claude-code-statusline --x",
                    "/code/claude-code-statusline/.venv/bin/claude-code-statusline",
                    "CLAUDE_CODE_STATUSLINE_OFFLINE=1 claude-code-statusline",
                    "env -i CLAUDE_CODE_STATUSLINE_CONFIG=~/c.json /x/claude-code-statusline",
                    "exec claude-code-statusline"):
        assert cli.is_ours(command), command
    for command in ("my-hud", "bash -c 'claude-code-statusline'", "node /opt/hud/claude-code-statusline.js", "",
                    "echo 'unclosed", "FOO=1 my-hud", "env my-hud", "claude-code-statusline-wrapper"):
        assert not cli.is_ours(command), command


def test_a_status_line_that_runs_the_old_name_of_the_command_is_ours_too():
    for command in ("cc-statusline", "/x/cc-statusline", "~/.local/bin/cc-statusline --x", "FOO=1 cc-statusline",
                    "env -i /code/cc-statusline/.venv/bin/cc-statusline", "exec cc-statusline"):
        assert cli.is_ours(command), command
    for command in ("bash -c 'cc-statusline'", "node /opt/hud/cc-statusline.js", "cc-statusline-wrapper"):
        assert not cli.is_ours(command), command


def test_install_replaces_the_command_of_an_old_install_without_keeping_it_as_the_previous_status_line(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    old = {"type": "command", "command": "/home/me/.local/bin/cc-statusline", "padding": 0}
    settings.write_text(json.dumps({"statusLine": old}))
    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == dict(old, command="/bin/claude-code-statusline",
                                                                  refreshInterval=cli.REFRESH_INTERVAL)
    assert not json.loads(config.read_text())["previous_command"]  # the old command is not a status line to put back

    settings.write_text(json.dumps({"statusLine": old}))
    config.write_text(json.dumps({"previous_command": "my-hud", "issue_url": "u"}))
    assert cli.main(["install"]) == 0
    cfg = json.loads(config.read_text())
    assert cfg["previous_command"] == "my-hud" and cfg["issue_url"] == "u"  # as it was
    assert json.loads(settings.read_text())["statusLine"]["command"] == "/bin/claude-code-statusline"

    config.write_text(json.dumps({"base_command": "~/.local/bin/cc-statusline", "previous_command": "cc-statusline"}))
    assert cli.main(["install"]) == 0
    cfg = json.loads(config.read_text())
    assert "base_command" not in cfg and not cfg["previous_command"]  # it would run the old name inside the new


def test_uninstall_works_on_an_old_install(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    old = {"type": "command", "command": "/home/me/.local/bin/cc-statusline", "padding": 2}
    settings.write_text(json.dumps({"statusLine": old}))
    config.write_text(json.dumps({"previous_command": "my-hud"}))
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == dict(old, command="my-hud")

    settings.write_text(json.dumps({"statusLine": old}))
    config.write_text(json.dumps({"previous_command": ""}))
    assert cli.main(["uninstall"]) == 0
    assert "statusLine" not in json.loads(settings.read_text())


def test_install_never_puts_claude_code_statusline_above_itself(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    # an earlier install wrote claude-code-statusline by another path, e.g. from a project's .venv
    settings.write_text(json.dumps({"statusLine": {"type": "command",
                                                   "command": "/code/x/.venv/bin/claude-code-statusline"}}))
    assert cli.main(["install"]) == 0
    assert not json.loads(config.read_text())["previous_command"]  # nothing of ours is kept to put back

    config.write_text(json.dumps({"base_command": "~/.local/bin/claude-code-statusline",
                                  "previous_command": "claude-code-statusline", "issue_url": "u"}))  # already broken
    assert cli.main(["install"]) == 0
    cfg = json.loads(config.read_text())
    assert "base_command" not in cfg and not cfg["previous_command"] and cfg["issue_url"] == "u"


def test_claude_code_statusline_inside_the_base_status_line_prints_nothing(claude_home, monkeypatch, capsys):
    assert cli.run_base(f'printf %s "${cli.NESTED_ENV}"', "{}") == "1"
    (claude_home / "config.json").write_text(json.dumps({"base_command": "echo BASE"}))
    monkeypatch.setenv(cli.NESTED_ENV, "1")
    assert cli.render_statusline("{}") == 0
    assert capsys.readouterr().out == ""


def test_install_keeps_the_status_line_you_have_now(claude_home, capsys):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    config.write_text(json.dumps({"previous_command": "old-hud"}))  # left from an earlier install
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "new-hud", "padding": 0}}))
    assert cli.main(["install"]) == 0
    assert json.loads(config.read_text())["previous_command"] == "new-hud"
    assert json.loads(settings.read_text())["statusLine"] == {
        "type": "command", "command": "/bin/claude-code-statusline", "padding": 0, "refreshInterval": cli.REFRESH_INTERVAL}
    assert "new-hud" in capsys.readouterr().out


def test_uninstall_leaves_a_status_line_that_is_not_claude_code_statusline(claude_home):
    settings = claude_home / "settings.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud"}}))
    assert cli.main(["install"]) == 0
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "other-hud"}}))  # switched since
    backups = set(claude_home.glob("settings.json.bak-*"))
    (claude_home / "cache").mkdir(exist_ok=True)
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["command"] == "other-hud"
    assert set(claude_home.glob("settings.json.bak-*")) == backups
    assert not (claude_home / "cache").exists()


def test_uninstall_restores_the_status_line_with_its_other_keys(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud", "padding": 2}}))
    assert cli.main(["install"]) == 0
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == {"type": "command", "command": "my-hud", "padding": 2}

    assert cli.main(["install"]) == 0
    # would bring us back: removed instead
    config.write_text(json.dumps({"previous_command": "claude-code-statusline"}))
    assert cli.main(["uninstall"]) == 0
    assert "statusLine" not in json.loads(settings.read_text())


def test_install_and_uninstall_stop_on_a_config_file_that_is_not_valid_json(claude_home, capsys):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    config.write_text('{"issue_url": "u",}')
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud"}}))
    assert cli.main(["install"]) == 1
    assert cli.main(["uninstall"]) == 1
    assert config.read_text() == '{"issue_url": "u",}'
    assert json.loads(settings.read_text())["statusLine"]["command"] == "my-hud"
    assert "config.json is not valid JSON" in capsys.readouterr().err


def test_a_refresh_that_outlives_uninstall_does_not_bring_the_cache_back(claude_home, monkeypatch):
    def summarize_while_uninstall_runs(*args, **kwargs):
        shutil.rmtree(cli.CACHE_DIR)  # uninstall removes the cache while the refresh still works
        return {"generated": 0}

    monkeypatch.setattr(cli, "summarize", summarize_while_uninstall_runs)
    monkeypatch.setattr(cli, "load_prices", lambda cache_dir: {})
    assert cli.main(["refresh"]) == 0
    assert not cli.CACHE_DIR.exists()


def test_removing_the_cache_leaves_nothing_behind(claude_home):
    (claude_home / "cache" / "agents").mkdir(parents=True)
    (claude_home / "cache" / "summary.json").write_text("{}")
    cli.remove_cache()
    cli.remove_cache()  # and again, with nothing left
    assert [p.name for p in claude_home.iterdir() if "cache" in p.name] == []


def test_a_refresh_that_outlives_the_uninstalled_tool_removes_its_cache(claude_home, monkeypatch):
    monkeypatch.setattr(cli, "summarize", lambda *a, **k: {"generated": 0})
    monkeypatch.setattr(cli, "load_prices", lambda cache_dir: {})
    assert cli.main(["refresh"]) == 0
    assert (cli.CACHE_DIR / "summary.json").exists()  # the ordinary case keeps it
    monkeypatch.setattr(cli.sys, "executable", str(claude_home / "gone" / "python"))  # uv removed our environment
    assert cli.main(["refresh"]) == 0
    assert not cli.CACHE_DIR.exists()


def test_writers_do_not_create_a_missing_cache_folder(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError):
        scan(tmp_path / "projects", tmp_path / "gone", time.time())
    table = {"claude-x": {"input_cost_per_token": 1e-6}}
    monkeypatch.delenv("CLAUDE_CODE_STATUSLINE_OFFLINE", raising=False)
    monkeypatch.setattr(pricing.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(json.dumps(table).encode()))
    assert pricing.load_prices(tmp_path / "gone") == {}
    assert not (tmp_path / "gone").exists()
    (tmp_path / "cache").mkdir()
    assert pricing.load_prices(tmp_path / "cache")["claude-x"]["input"] == 1e-6


def test_two_changes_in_the_same_second_keep_both_backups(claude_home, monkeypatch):
    (claude_home / "settings.json").write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud"}}))
    monkeypatch.setattr(cli.time, "strftime", lambda fmt: "20261202-120000")
    assert cli.main(["install"]) == 0
    assert cli.main(["uninstall"]) == 0
    assert len(list(claude_home.glob("settings.json.bak-*"))) == 2


def test_install_says_when_a_status_line_is_shown_above_ours(claude_home, capsys):
    (claude_home / "config.json").write_text(json.dumps({"previous_command": "", "base_command": "my-hud"}))
    assert cli.main(["install"]) == 0  # base_command is still shown above our lines, when you set it
    out = capsys.readouterr().out
    assert "my-hud" in out and "base_command" in out


def test_install_moves_the_status_line_an_older_version_kept_as_base_command(claude_home, capsys):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "/bin/cc-statusline"}}))  # 0.1.0
    config.write_text(json.dumps({"base_command": "my-hud", "issue_url": "u"}))  # how 0.1.0 kept it, and showed it above
    assert cli.main(["install"]) == 0
    cfg = json.loads(config.read_text())
    assert cfg["previous_command"] == "my-hud" and "base_command" not in cfg and cfg["issue_url"] == "u"
    assert "my-hud" in capsys.readouterr().out
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["command"] == "my-hud"


def test_uninstall_leaves_out_a_base_command_you_set_yourself(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    assert cli.main(["install"]) == 0  # no status line before
    cfg = json.loads(config.read_text())
    config.write_text(json.dumps(dict(cfg, base_command="my-prompt")))
    assert cli.main(["uninstall"]) == 0
    assert "statusLine" not in json.loads(settings.read_text())


def test_uninstall_puts_back_a_status_line_an_older_version_kept_as_base_command(claude_home):
    settings = claude_home / "settings.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "/bin/cc-statusline"}}))  # 0.1.0
    (claude_home / "config.json").write_text(json.dumps({"base_command": "my-hud"}))
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["command"] == "my-hud"


def test_running_install_again_leaves_the_settings_file_alone(claude_home):
    settings = claude_home / "settings.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud"}}))
    assert cli.main(["install"]) == 0
    written, backups = settings.stat().st_mtime_ns, list(claude_home.glob("settings.json.bak-*"))
    time.sleep(0.01)
    assert cli.main(["install"]) == 0
    assert settings.stat().st_mtime_ns == written
    assert list(claude_home.glob("settings.json.bak-*")) == backups


# --- Claude Code runs the status line every 10 seconds, so that what the background counts shows without a prompt ---

def test_install_has_claude_code_run_the_status_line_every_few_seconds(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud", "padding": 2}}))
    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == {
        "type": "command", "command": "/bin/claude-code-statusline", "padding": 2, "refreshInterval": cli.REFRESH_INTERVAL}
    assert json.loads(config.read_text())["refresh_interval_added"] is True  # so that uninstall takes it out again


@pytest.mark.parametrize("command", ["my-hud", "/home/me/.local/bin/claude-code-statusline"])
def test_install_keeps_the_refresh_interval_a_status_line_already_has(claude_home, command):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": command, "refreshInterval": 30}}))
    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["refreshInterval"] == 30  # yours, on whichever status line
    assert "refresh_interval_added" not in json.loads(config.read_text())  # nothing added: uninstall leaves it


def test_uninstall_takes_out_the_refresh_interval_install_added_and_leaves_yours(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    hud = {"type": "command", "command": "my-hud", "padding": 2}
    settings.write_text(json.dumps({"statusLine": hud}))
    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["refreshInterval"] == cli.REFRESH_INTERVAL
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == hud  # as it was, without our interval
    assert "refresh_interval_added" not in json.loads(config.read_text())  # the flag goes too

    hud["refreshInterval"] = 30
    settings.write_text(json.dumps({"statusLine": hud}))
    assert cli.main(["install"]) == 0
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == hud  # an interval you had stays


def test_uninstall_copes_with_an_interval_that_is_gone_though_install_added_it(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "/bin/claude-code-statusline"}}))
    config.write_text(json.dumps({"previous_command": "my-hud", "refresh_interval_added": True}))  # you took it out
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == {"type": "command", "command": "my-hud"}
    assert "refresh_interval_added" not in json.loads(config.read_text())


def test_a_status_line_that_is_not_ours_does_not_inherit_the_flag_of_an_earlier_install(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    config.write_text(json.dumps({"previous_command": "", "refresh_interval_added": True}))  # an earlier install's
    own = {"type": "command", "command": "other-hud", "refreshInterval": 10}  # switched to since, interval its own
    settings.write_text(json.dumps({"statusLine": own}))
    assert cli.main(["install"]) == 0
    assert "refresh_interval_added" not in json.loads(config.read_text())
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == own  # its interval is not ours to take out


def test_installing_over_our_own_status_line_keeps_the_flag_and_moves_an_interval_it_added(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    ours = {"type": "command", "command": "/old/place/claude-code-statusline", "refreshInterval": 30}  # you set it
    settings.write_text(json.dumps({"statusLine": ours}))
    config.write_text(json.dumps({"previous_command": "my-hud", "refresh_interval_added": True}))
    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == dict(ours, command="/bin/claude-code-statusline")
    assert json.loads(config.read_text())["refresh_interval_added"] is True
    for earlier in (10, 2):  # what earlier versions added
        settings.write_text(json.dumps({"statusLine": dict(ours, refreshInterval=earlier)}))
        assert cli.main(["install"]) == 0
        assert json.loads(settings.read_text())["statusLine"]["refreshInterval"] == cli.REFRESH_INTERVAL
    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"] == {"type": "command", "command": "my-hud"}


# --- the first install counts the usage itself, so that the first prompt shows every line ---

def test_install_counts_the_usage_before_it_ends_when_nothing_is_counted_yet(claude_home, monkeypatch, capsys):
    spawned, said_first = [], []

    def summarize_after_it_was_said(*args, **kwargs):
        said_first.append("Counting your Claude usage for the first time" in capsys.readouterr().out)
        return {"generated": 123}

    monkeypatch.setattr(cli, "summarize", summarize_after_it_was_said)
    monkeypatch.setattr(cli, "spawn", lambda *args: spawned.append(args))
    assert cli.main(["install"]) == 0
    assert said_first == [True]  # counted once, and the line came first: the count is what takes the time
    assert json.loads((cli.CACHE_DIR / "summary.json").read_text()) == {"generated": 123}  # there for the first prompt
    assert spawned == []


def test_install_leaves_the_counting_to_the_background_when_a_summary_exists(claude_home, monkeypatch, capsys):
    (claude_home / "cache").mkdir()
    (claude_home / "cache" / "summary.json").write_text(json.dumps({"generated": 0}))
    spawned, counted = [], []

    def summarize_and_note_it(*args, **kwargs):
        counted.append(args)
        return {"generated": 1}

    monkeypatch.setattr(cli, "summarize", summarize_and_note_it)
    monkeypatch.setattr(cli, "spawn", lambda *args: spawned.append(args))
    assert cli.main(["install"]) == 0
    assert spawned == [("refresh",)] and counted == []  # as before: the numbers it shows are old, but there
    assert "Counting" not in capsys.readouterr().out


def test_the_burn_line_gets_the_window_of_the_five_hour_limit(claude_home, monkeypatch, capsys):
    (claude_home / "cache").mkdir()
    (claude_home / "config.json").write_text(json.dumps({"lines": {"context": False}}))  # the bars off
    limits = {"five_hour": {"used_percentage": 79, "resets_at": 1_796_730_600}}
    cli.render_statusline(json.dumps({"rate_limits": limits}))
    capsys.readouterr()
    asked = []
    monkeypatch.setattr(cli, "summarize", lambda *args, **kwargs: asked.append(kwargs) or {"generated": 1})
    cli.refresh_summary()
    assert asked[0]["limit_resets"] == 1_796_730_600  # the refresh in the background has no stdin: the cache tells it


def test_the_burn_line_comes_back_soon_after_the_five_hour_window_renews(claude_home, monkeypatch):
    (claude_home / "cache").mkdir()
    (claude_home / "config.json").write_text(json.dumps({"lines": {"work": False, "usage": False, "week": False}}))
    now = 1_796_738_640  # four minutes into the window that began at 16:00
    window = {"five_hour": {"used_percentage": 2, "resets_at": 1_796_756_400}}
    seen = []
    monkeypatch.setattr(cli.time, "time", lambda: now)
    monkeypatch.setattr(cli, "spawn", lambda *args: seen.append(json.loads(
        (claude_home / "cache" / "limits" / "rate_limits.json").read_text())["five_hour"]["resets_at"]))

    def refreshed(age, burn_ends, limits=window):
        summary = {"generated": now - age, "burn": burn_ends and {"per_hour": 6, "projected": 27, "ends": burn_ends}}
        (claude_home / "cache" / "summary.json").write_text(json.dumps(summary))
        seen.clear()
        cli.render_statusline(json.dumps({"rate_limits": limits}))
        return bool(seen)

    assert refreshed(90, burn_ends=1_796_738_400)  # counted in the window before: refreshed long before 5 minutes
    assert seen == [1_796_756_400]  # and the refresh finds the new window in the cache
    assert refreshed(90, burn_ends=None)  # the window too young for a rate: tried again a minute later
    assert not refreshed(30, burn_ends=None)  # not more often
    assert not refreshed(90, burn_ends=1_796_756_400)  # this window's burn: 5 minutes, as before
    assert refreshed(301, burn_ends=1_796_756_400)
    ended = {"five_hour": {"used_percentage": 40, "resets_at": now - 60}}
    (claude_home / "cache" / "limits" / "rate_limits.json").write_text(json.dumps(ended))
    assert not refreshed(90, burn_ends=None, limits={})  # the window over, no new one yet: no rate to wait for


def test_install_is_done_even_when_counting_the_usage_fails(claude_home, monkeypatch, capsys):
    def summarize_without_disk(*args, **kwargs):
        raise OSError(28, "No space left on device")

    spawned = []
    monkeypatch.setattr(cli, "summarize", summarize_without_disk)
    monkeypatch.setattr(cli, "spawn", lambda *args: spawned.append(args))
    assert cli.main(["install"]) == 0  # the status line is installed, which is what install is for
    assert json.loads(cli.SETTINGS.read_text())["statusLine"]["command"] == "/bin/claude-code-statusline"
    assert "No space left on device" in capsys.readouterr().err
    assert spawned == [("refresh",)]  # the background tries again


# --- what a version before 0.2.0 left behind: its settings and cache folders, named cc-statusline ---

@pytest.fixture
def home(claude_home, monkeypatch):
    """claude_home, but with the settings and the cache in their default places, in a made-up home."""
    monkeypatch.setenv("HOME", str(claude_home / "home"))
    for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "CLAUDE_CODE_STATUSLINE_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli, "CACHE_DIR", claude_home / "home" / ".cache" / "claude-code-statusline")
    return claude_home / "home"


@pytest.fixture
def quick_refresh(monkeypatch):
    """A refresh that reads no transcripts and downloads no prices: it writes summary.json and nothing else."""
    monkeypatch.setattr(cli, "summarize", lambda *a, **k: {"generated": 0})
    monkeypatch.setattr(cli, "load_prices", lambda cache_dir: {})


def old_name(folder: Path) -> Path:
    return folder.with_name("cc-statusline")


def test_the_settings_folder_of_an_older_version_moves_to_the_new_name(home, capsys):
    new = home / ".config" / "claude-code-statusline"
    # moved, not rewritten: the same bytes, down to the layout
    text = '{"issue_url": "https://tracker.test/browse/{key}",\n  "previous_command": "my-hud"}\n'
    old_name(new).mkdir(parents=True)
    (old_name(new) / "config.json").write_text(text)
    assert load_config()["previous_command"] == "my-hud"
    assert (new / "config.json").read_text() == text
    assert not old_name(new).exists()
    assert capsys.readouterr() == ("", "")  # quietly: what the status line prints is what Claude Code shows


def test_the_cache_folder_of_an_older_version_moves_to_the_new_name(home, quick_refresh):
    old = old_name(cli.CACHE_DIR)
    (old / "sessions").mkdir(parents=True)
    (old / "sessions" / "s.json").write_text('{"offset": 7}')
    assert cli.main(["refresh"]) == 0
    assert (cli.CACHE_DIR / "sessions" / "s.json").read_text() == '{"offset": 7}'
    assert (cli.CACHE_DIR / "summary.json").exists()  # the refresh went on in the moved folder
    assert not old.exists()


def test_the_status_line_reads_the_numbers_an_older_version_cached(home, capsys):
    old = old_name(cli.CACHE_DIR)
    old.mkdir(parents=True)
    (old / "summary.json").write_text(json.dumps({
        "generated": time.time(), "today": {"tokens": 1e6, "cost": 2.0}, "avg_day_cost": None,
        "last_30_days": {"tokens": 1e7, "cost": 20.0}, "last_6_months": {"tokens": 1e8, "cost": 200.0},
        "week": {"cost": 58.0}, "commits_week": {"commits": 9, "repos": 3},
        "commits_today": {"commits": 1, "repos": 1}}))
    assert cli.render_statusline("{}") == 0
    assert "This week: 9 commits · 3 repos · $58" in plain(capsys.readouterr().out)
    assert (cli.CACHE_DIR / "summary.json").exists() and not old.exists()


def test_install_finds_the_summary_an_older_version_cached(home, monkeypatch):
    old = old_name(cli.CACHE_DIR)
    old.mkdir(parents=True)
    (old / "summary.json").write_text(json.dumps({"generated": 0}))
    spawned, counted = [], []

    def summarize_and_note_it(*args, **kwargs):
        counted.append(args)
        return {"generated": 1}

    monkeypatch.setattr(cli, "summarize", summarize_and_note_it)
    monkeypatch.setattr(cli, "spawn", lambda *args: spawned.append(args))
    assert cli.main(["install"]) == 0
    assert spawned == [("refresh",)] and counted == []  # already counted: not a first time
    assert json.loads((cli.CACHE_DIR / "summary.json").read_text()) == {"generated": 0} and not old.exists()


def test_uninstall_removes_the_cache_of_an_older_version_too(home):
    old = old_name(cli.CACHE_DIR)
    old.mkdir(parents=True)
    (old / "summary.json").write_text("{}")
    assert cli.main(["uninstall"]) == 0
    assert not old.exists() and not cli.CACHE_DIR.exists()


@pytest.mark.parametrize("new_folder_has", ["files", "nothing"])
def test_a_folder_that_already_has_the_new_name_is_never_overwritten(home, quick_refresh, new_folder_has):
    folders = [home / ".config" / "claude-code-statusline", cli.CACHE_DIR]
    for new in folders:
        old_name(new).mkdir(parents=True)
        (old_name(new) / "kept.txt").write_text("old")
        new.mkdir()
        if new_folder_has == "files":
            (new / "kept.txt").write_text("new")
    load_config()
    assert cli.main(["refresh"]) == 0
    for new in folders:
        assert (old_name(new) / "kept.txt").read_text() == "old"  # stays where it is
        assert [f.read_text() for f in new.glob("kept.txt")] == (["new"] if new_folder_has == "files" else [])


def test_an_old_install_is_taken_over_with_its_settings_and_its_previous_status_line(home):
    old = {"type": "command", "command": "/home/me/.local/bin/cc-statusline", "padding": 0}
    cli.SETTINGS.write_text(json.dumps({"statusLine": old}))
    config_dir = home / ".config" / "claude-code-statusline"
    old_name(config_dir).mkdir(parents=True)
    (old_name(config_dir) / "config.json").write_text(
        json.dumps({"previous_command": "my-hud", "issue_url": "https://tracker.test/browse/{key}"}))

    assert cli.main(["install"]) == 0
    assert json.loads(cli.SETTINGS.read_text())["statusLine"] == dict(old, command="/bin/claude-code-statusline",
                                                                      refreshInterval=cli.REFRESH_INTERVAL)
    cfg = json.loads((config_dir / "config.json").read_text())
    assert cfg["previous_command"] == "my-hud" and cfg["issue_url"] == "https://tracker.test/browse/{key}"
    assert not old_name(config_dir).exists()

    assert cli.main(["uninstall"]) == 0
    assert json.loads(cli.SETTINGS.read_text())["statusLine"]["command"] == "my-hud"
