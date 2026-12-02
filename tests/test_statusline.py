import io
import json
import re
import shutil
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from cc_statusline import cli, pricing, render
from cc_statusline.agents import agents_summary
from cc_statusline.stats import burn_rate, months_ago, summarize
from cc_statusline.usage import cost_of, parse_file, scan

PRICES = {"claude-opus-5-5": {"input": 4e-6, "output": 2e-5, "cache_write": 5e-6, "cache_write_1h": 8e-6, "cache_read": 2e-7}}
SID = "11111111-2222-3333-4444-555555555555"
USAGE = {"input_tokens": 10, "output_tokens": 100, "cache_creation_input_tokens": 1000,
         "cache_creation": {"ephemeral_1h_input_tokens": 1000}, "cache_read_input_tokens": 5000}
ONE_RESPONSE = 10 * 4e-6 + 100 * 2e-5 + 1000 * 8e-6 + 5000 * 2e-7


def plain(text: str) -> str:
    return re.sub(r"\x1b\]8;;[^\x1b]*\x1b\\", "", re.sub(r"\x1b\[[0-9;]*m", "", text))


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


def test_burn_rate_follows_the_five_hour_block():
    start = 1_800_000_000 - 1_800_000_000 % 3600  # a full hour
    files = {"f": {"recent": [[start + 600, "claude-opus-5-5", [0, 0, 0, 0, 0]],
                              [start + 4200, "claude-opus-5-5", [0, 1000, 0, 0, 0]]]}}
    b = burn_rate(files, PRICES, now=start + 4300)
    assert b["ends"] == start + 5 * 3600
    assert b["per_hour"] == pytest.approx(1000 * 2e-5)  # one hour between first and last response
    # after 5 hours of silence there is no active block
    assert burn_rate(files, PRICES, now=start + 4200 + 5 * 3600) is None


def test_months_ago_clamps_the_day():
    assert months_ago(date(2026, 8, 31), 6) == date(2026, 2, 28)
    assert months_ago(date(2026, 3, 15), 6) == date(2025, 9, 15)


# --- agents ---

def test_agents_running_done_types_and_cost(tmp_path):
    now = time.time()
    transcript = write_jsonl(tmp_path / "p" / f"{SID}.jsonl", [])
    sub = transcript.with_suffix("") / "subagents"
    for name, kind, finished in [("a1", "Explore", True), ("a2", "Explore", None), ("a3", "Plan", None)]:
        write_jsonl(sub / f"agent-{name}.jsonl", [assistant(f"m-{name}", now - 5)])
        meta = {"agentType": kind} | ({"finished": finished} if finished else {})
        (sub / f"agent-{name}.meta.json").write_text(json.dumps(meta))
    (tmp_path / "cache").mkdir()
    a = agents_summary(transcript, tmp_path / "cache", PRICES, now)
    assert (a["running"], a["done"]) == (2, 1)  # a1 says finished; a2 and a3 wrote seconds ago
    assert dict(a["types"]) == {"Explore": 2, "Plan": 1}
    assert a["cost"] == pytest.approx(3 * ONE_RESPONSE)
    assert agents_summary(transcript, tmp_path / "cache", PRICES, now + 120)["running"] == 0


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


def test_work_line_links_the_issue_key_from_the_branch():
    line = render.work_line("PAY-512-refund-retries", 97, 37, 3, "https://tracker.test/browse/{key}")
    assert plain(line) == "PAY-512 │ +97 −37 │ 3 commits today"
    assert "https://tracker.test/browse/PAY-512" in line
    assert plain(render.work_line("main", 0, 0, 1)) == "+0 −0 │ 1 commit today"


# --- install / uninstall ---

@pytest.fixture
def claude_home(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(cli, "own_command", lambda: "/bin/cc-statusline")
    monkeypatch.setattr(cli, "spawn", lambda *a: None)
    monkeypatch.setenv("CC_STATUSLINE_CONFIG", str(tmp_path / "config.json"))
    return tmp_path


def test_install_keeps_the_old_status_line_on_top_and_uninstall_restores_it(claude_home):
    settings = claude_home / "settings.json"
    settings.write_text(json.dumps({"model": "opus", "statusLine": {"type": "command", "command": "my-hud"}}))

    assert cli.main(["install"]) == 0
    assert json.loads(settings.read_text()) == {"model": "opus", "statusLine": {"type": "command", "command": "/bin/cc-statusline"}}
    assert json.loads((claude_home / "config.json").read_text())["base_command"] == "my-hud"
    assert list(claude_home.glob("settings.json.bak-*"))

    assert cli.main(["install"]) == 0  # running it again does not wrap itself
    assert json.loads((claude_home / "config.json").read_text())["base_command"] == "my-hud"

    assert cli.main(["uninstall"]) == 0
    assert json.loads(settings.read_text())["statusLine"]["command"] == "my-hud"


def test_install_without_settings_file(claude_home):
    assert cli.main(["install"]) == 0
    assert json.loads((claude_home / "settings.json").read_text())["statusLine"]["command"] == "/bin/cc-statusline"


def test_a_status_line_that_runs_cc_statusline_is_ours():
    for command in ("/home/me/.local/bin/cc-statusline", "cc-statusline", "~/.local/bin/cc-statusline --x",
                    "/code/cc-statusline/.venv/bin/cc-statusline", "CC_STATUSLINE_OFFLINE=1 cc-statusline",
                    "env -i CC_STATUSLINE_CONFIG=~/c.json /x/cc-statusline", "exec cc-statusline"):
        assert cli.is_ours(command), command
    for command in ("my-hud", "bash -c 'cc-statusline'", "node /opt/hud/cc-statusline.js", "", "echo 'unclosed",
                    "FOO=1 my-hud", "env my-hud", "cc-statusline-wrapper"):
        assert not cli.is_ours(command), command


def test_install_never_puts_cc_statusline_above_itself(claude_home):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    # an earlier install wrote cc-statusline by another path, e.g. from a project's .venv
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "/code/x/.venv/bin/cc-statusline"}}))
    assert cli.main(["install"]) == 0
    assert "base_command" not in json.loads(config.read_text())

    config.write_text(json.dumps({"base_command": "~/.local/bin/cc-statusline", "issue_url": "u"}))  # already broken
    assert cli.main(["install"]) == 0
    cfg = json.loads(config.read_text())
    assert "base_command" not in cfg and cfg["issue_url"] == "u"


def test_cc_statusline_inside_the_base_status_line_prints_nothing(claude_home, monkeypatch, capsys):
    assert cli.run_base(f'printf %s "${cli.NESTED_ENV}"', "{}") == "1"
    (claude_home / "config.json").write_text(json.dumps({"base_command": "echo BASE"}))
    monkeypatch.setenv(cli.NESTED_ENV, "1")
    assert cli.render_statusline("{}") == 0
    assert capsys.readouterr().out == ""


def test_install_puts_the_status_line_you_have_now_on_top(claude_home, capsys):
    settings, config = claude_home / "settings.json", claude_home / "config.json"
    config.write_text(json.dumps({"base_command": "old-hud"}))  # left from an earlier install
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "new-hud", "padding": 0}}))
    assert cli.main(["install"]) == 0
    assert json.loads(config.read_text())["base_command"] == "new-hud"
    assert json.loads(settings.read_text())["statusLine"] == {"type": "command", "command": "/bin/cc-statusline", "padding": 0}
    assert "new-hud" in capsys.readouterr().out


def test_uninstall_leaves_a_status_line_that_is_not_cc_statusline(claude_home):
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
    config.write_text(json.dumps({"base_command": "cc-statusline"}))  # a base that would run us: removed instead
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
    monkeypatch.delenv("CC_STATUSLINE_OFFLINE", raising=False)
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


def test_install_says_when_an_earlier_status_line_stays_on_top(claude_home, capsys):
    (claude_home / "config.json").write_text(json.dumps({"base_command": "my-hud"}))
    assert cli.main(["install"]) == 0  # no status line now, but one saved from an earlier install
    out = capsys.readouterr().out
    assert "my-hud" in out and "base_command" in out


def test_running_install_again_leaves_the_settings_file_alone(claude_home):
    settings = claude_home / "settings.json"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "my-hud"}}))
    assert cli.main(["install"]) == 0
    written, backups = settings.stat().st_mtime_ns, list(claude_home.glob("settings.json.bak-*"))
    time.sleep(0.01)
    assert cli.main(["install"]) == 0
    assert settings.stat().st_mtime_ns == written
    assert list(claude_home.glob("settings.json.bak-*")) == backups

