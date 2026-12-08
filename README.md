# claude-code-statusline

A status line for [Claude Code](https://docs.anthropic.com/en/docs/claude-code): the model, branch and session time,
how full the context is and how much of your usage limits is left, what Claude is doing right now (tools, subagents,
todos), the lines it changed and your commits, and how many tokens and dollars you use today, this week and over
months.

![claude-code-statusline in a terminal: model, branch and session time; context and usage limit bars; running and finished tools; a running subagent; the current todo; lines changed, commits and tokens; usage today, over 30 days and 6 months; commits this week; the burn rate](demo/statusline.png)

*Made-up data. Lines with nothing to show are left out, and every line can be turned off.*

Plain Python, no dependencies: it reads what Claude Code passes to the status line, the session's transcript and git.

## Install

One command, on macOS or Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/linnykoleh/claude-code-statusline/main/install.sh | bash
```

The computer needs only `curl` and Claude Code: no Python, Homebrew or administrator rights. The script installs
what is missing, then the `claude-code-statusline` command, and makes it Claude Code's status line:

| What | Why | How |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | installs and runs `claude-code-statusline` in its own environment | `mise use -g uv`, else Homebrew, else uv's own installer into `~/.local/bin` |
| Python | runs `claude-code-statusline` (3.9 or later) | downloaded by uv for `claude-code-statusline` alone; a Python already on the computer is not used |
| `claude-code-statusline` | this tool, no other packages | `uv tool install` |
| the status line | Claude Code runs `claude-code-statusline` on every status line update | `claude-code-statusline install` backs up `~/.claude/settings.json`, sets `claude-code-statusline` as the status line command and keeps your previous status line for `uninstall` to put back |

The new lines appear on Claude Code's next status line update: send a message or restart Claude Code.

When `~/.local/bin` is not on your PATH yet, the script adds it in your shell's profile (`uv tool update-shell`):
open a new terminal to run `claude-code-statusline` yourself. Claude Code does not need it, it runs
`claude-code-statusline` by its full path.

git is optional: without it the issue key from the branch is not shown and the commit counts stay at 0. On macOS
git comes with the Command Line Tools (`xcode-select --install`). On Ubuntu and Debian `curl` may be missing:
`sudo apt install curl`.

Already have uv? Install directly, then make it the status line:

```bash
uv tool install https://github.com/linnykoleh/claude-code-statusline/archive/refs/heads/main.tar.gz
# or, with git: pipx install git+https://github.com/linnykoleh/claude-code-statusline
claude-code-statusline install
```

From a clone:

```bash
git clone https://github.com/linnykoleh/claude-code-statusline.git
cd claude-code-statusline
./install.sh          # or: mise run install
```

## Upgrade

Run the install command again, the same way you installed:

```bash
curl -fsSL https://raw.githubusercontent.com/linnykoleh/claude-code-statusline/main/install.sh | bash
# or: uv tool upgrade --reinstall claude-code-statusline-cli
# or: pipx reinstall claude-code-statusline-cli
# or, in a clone: git pull && ./install.sh
```

The script prints the version change, for example `Upgraded claude-code-statusline 0.1.0 -> 0.2.0`.
`claude-code-statusline --version` shows the version you have. Claude Code keeps using the same command, so there is
nothing to set up again, with one exception:

**0.2.0 renames the command** from `cc-statusline` to `claude-code-statusline`. Re-running the installer, or
`claude-code-statusline install` after `uv tool upgrade --reinstall claude-code-statusline-cli`, moves Claude Code's
status line to the new name and keeps the status line you had before for `uninstall`; until then Claude Code runs a
command that is gone. Your settings and cache move to the new name by themselves, to `~/.config/claude-code-statusline`
and `~/.cache/claude-code-statusline`. The environment variables change likewise: `CC_STATUSLINE_CONFIG` is now
`CLAUDE_CODE_STATUSLINE_CONFIG` and `CC_STATUSLINE_OFFLINE` is `CLAUDE_CODE_STATUSLINE_OFFLINE`.

## The lines

| Line | Shows |
|---|---|
| session | the model and its effort (`[Opus 5.5 xhigh]`; `max·turn` when a skill or ultrathink raised it for the prompt, `fast` in fast mode, `no think` with thinking off) · the project and its git branch, `*` when there are changes not yet committed (the issue key in the branch, `PAY-512`, is a link if `issue_url` is set) · the session's name, from `/rename` or the one Claude made up · how long the session has run · its cost so far · how fast its last response was written, for two minutes after it |
| context | how full the context window is: green below 50 %, yellow up to 80 %, red from 80 %. Since Claude Code 2.1.336 the percentage is of the room before it compacts the conversation, or of the whole window when auto-compact is off · your 5-hour and weekly usage limits and when they reset (Pro and Max plans; Claude Code sends them), shown from the start of a session |
| tools | what the session does, marked as in [Claude Code Sessions](https://github.com/linnykoleh/claude-code-sessions): green and turning while Claude works, pink while it needs you (a permission prompt, a question), blue while it waits for your next prompt; Claude Code itself says which. Next to the mark, the prompt: its number, for how long and what it has cost (`◐ #12 1m 12s · $0.42`, `◉ #12 2m 5s · $0.42 │ needs you`), and when it is done, how long Claude has waited for you and how long the prompt cache stays warm (`○ #12 52s · $0.31 │ idle 3m · cache 2m`; `cache cold, next prompt +450k tok` once it has gone cold) · the skill at work (`◐ skill tdd`) · the tools running now and what they work on (`◐ Edit: refund.py`) · what went wrong in the prompt: the last tool call that failed (`✗ Bash: npm test`), calls refused by the auto mode, by you or by a rule (`⊘ 1 auto-blocked`), API errors, failing hooks and MCP servers that dropped (`⚠ API 429 ×2 · hook ✗ Stop`) · the four tools the session used most, with their failed calls (`✓ Bash ×12 (2✗)`). What does not fit the terminal is left out, from the end |
| agents | the session's subagents: the one running now, what it does and for how long, how many are done, their types, tokens and cost. Shown once the session has used one |
| todos | the todo Claude is working on and how many of the list are done |
| work | lines Claude added and removed in this session, and in how many files · your commits today · the branch's pull request or merge request and its review state, a link (`PR #12 approved`) · the session's tokens: input, output and prompt cache |
| usage | tokens and cost today, compared with your average day over the last 30 days, then the last 30 days and the last 6 months |
| week | your commits since Monday, in how many repos, and the cost since Monday |
| burn | cost per hour in the current 5-hour usage window and where it will end up when the window closes |

A dim line parts the session's own lines from the usage, week and burn lines, which count all your sessions.

Colours: numbers are as dim as their labels, but for the session's time and cost on the first line, which are in your
terminal's own colour. Colour marks what to look at: running tools and agents yellow, lines added green and removed
red, a failed call's `✗` red, a cache about to go cold or cold yellow, what the session does green, pink or blue, and the context and usage limit bars and their
percentages by how full they are.

**Cost** is what the tokens would cost at Anthropic API list prices. On a Pro or Max subscription you do not pay this; read it as a measure of how much work Claude did. Prices come from [LiteLLM's public price table](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json), the source [ccusage](https://github.com/ryoppippi/ccusage) uses, and the numbers match `ccusage daily` and `ccusage blocks --active`.

**Commits** are counted in every git repo where you ran Claude Code in the last 30 days, with each repo's `user.email` as the author. Add folders with `repo_dirs` to count other repos too.

## Settings

Optional, in `~/.config/claude-code-statusline/config.json`:

```json
{
  "issue_url": "https://tracker.example.com/browse/{key}",
  "repo_dirs": ["~/code", "~/work"],
  "lines": { "session": true, "context": true, "tools": true, "agents": true, "todos": true,
             "work": true, "usage": true, "week": true, "burn": false }
}
```

| Key | Meaning |
|---|---|
| `issue_url` | link for the issue key; `{key}` is replaced with it. Without it the key is plain text |
| `repo_dirs` | also count commits in every repo under these folders (up to 3 levels deep) |
| `lines` | turn single lines off |
| `base_command` | another status line command whose output goes above ours; not set unless you set it (0.1.0 kept the status line you had here and showed it above; the next install moves it to `previous_command`) |
| `previous_command` | the status line you had before `claude-code-statusline install`; `claude-code-statusline uninstall` puts it back |
| `refresh_interval_added` | set by `claude-code-statusline install` when it added `refreshInterval: 1` to the status line, so that Claude Code runs it every second, the least it allows: the working mark turns a quarter at each run, and what is counted in the background shows without a new prompt. A run takes about 0.08 s. An upgrade moves the 10 or 2 seconds that earlier versions added to 1; `uninstall` takes the interval out again only when this is set, and an interval you set yourself is never changed |

Environment variables: `CLAUDE_CONFIG_DIR` (default `~/.claude`), `XDG_CACHE_HOME` (cache, default `~/.cache`), `CLAUDE_CODE_STATUSLINE_CONFIG` (settings file), `CLAUDE_CODE_STATUSLINE_OFFLINE=1` (never download prices).

## How it works

- Claude Code runs `claude-code-statusline` on every status line update and passes the session as JSON on stdin: the model, the folder, the session's cost and time, how full the context is, and the usage limits.
- Claude Code learns the usage limits from the API's answers, so a new session has none before its first request. The limits are your account's, the same in every session: the cache keeps the newest numbers any session has seen, and every session shows those, from its first second. A window that has reset since shows 0 %. Before Claude Code sends the first request, the context shows 0 % too.
- The session's tools, todos, name, tokens and output speed come from its transcript, `~/.claude/projects/<project>/<session>.jsonl`. Each update reads only what was added since the previous one; the first update of a long session reads it in the background. Each response counts once, though Claude Code logs it in several records.
- The branch and the `*` come from a `git status` that takes no locks, so it does not get in the way of your own git commands. Programs that a repository's own config names are not run: no fsmonitor hook, filter or gpg, and with git 2.45 or later no fetch either. A `.git` that came with a download cannot get them run by the status line looking at the folder.
- Usage over days and months comes from all transcripts (sessions and their subagents). They are read in the background at most every 5 minutes, and only files that changed are read again. The agents line refreshes every 5 seconds. Rendering reads the cached numbers, so it stays fast.
- Everything stays on your machine. The only network request downloads the public price table, once a week.

## Uninstall

```bash
curl -fsSL https://raw.githubusercontent.com/linnykoleh/claude-code-statusline/main/install.sh | bash -s -- --uninstall
# or: claude-code-statusline uninstall && uv tool uninstall claude-code-statusline-cli
# or, installed with pipx: claude-code-statusline uninstall && pipx uninstall claude-code-statusline-cli
```

This puts the status line you had before back in `~/.claude/settings.json` and removes the cache. A status line you have switched to since then stays as it is. Settings in `~/.config/claude-code-statusline` are kept, and uv stays installed.

## Troubleshooting

- **`claude-code-statusline: command not found` after installing.** Open a new terminal: the script added `~/.local/bin` to PATH in your shell's profile, and a terminal opened before that does not see it. If it is still not found, run `uv tool update-shell` and open a new terminal. The status line works either way: Claude Code runs it by its full path.
- **The lines do not appear.** Claude Code reloads the status line on its next update; send a message or restart it. Check that `~/.claude/settings.json` has `"statusLine": {"type": "command", "command": ".../claude-code-statusline"}`.
- **Usage lines are missing right after installing.** `claude-code-statusline install` counts your transcripts once before it ends, which takes a few seconds per GB of history. If that failed or was interrupted, the count runs in the background instead and the lines appear at the first status line update after it.
- **No context bar or usage limits.** Claude Code sends them in newer versions, and the limits only on Pro and Max plans. Update Claude Code; the other lines work without them.
- **Old days are missing.** Claude Code deletes transcripts older than 30 days by default. Keep a year with `"cleanupPeriodDays": 365` in `~/.claude/settings.json`.
- **Cost shows `$?`.** No price is known for a model yet, or the price table could not be downloaded.
- **No `*` after the branch, though there are changes.** The repository's own config has a filter (git-crypt, nbstripout, git-lfs set up with `--local`) that `git status` would run to compare files, so the status line shows the branch alone. Changes inside submodules do not count either. git older than 2.26 shows no `*` at all.

## Development

```bash
mise install          # uv
mise run test         # or: uv run --group dev pytest -q
echo '{}' | uv run claude-code-statusline
uv run python demo/make_demo.py   # redraw demo/statusline.png on made-up data (needs Google Chrome or Chromium)
```

Bump `__version__` in `src/claude_code_statusline/__init__.py` with each release: the installer then prints the version
change, and `uv tool upgrade` picks it up without `--reinstall`.

Code in `src/claude_code_statusline/`: `usage.py` reads transcripts, `stats.py` sums them up, `session.py` follows the current session, `agents.py` its subagents, `render.py` the text and colours, `cli.py` rendering, background refreshes and install.
