# claude-code-statusline

**A status line for [Claude Code](https://docs.anthropic.com/en/docs/claude-code) that shows what every prompt costs,
and why.** Context and the 5-hour and weekly usage limits, the tools and subagents at work, todos, lines changed,
commits and pull requests, and the tokens and dollars of this session, this project and all your projects, today, this
week and over months.

[![Version](https://img.shields.io/github/v/tag/linnykoleh/claude-code-statusline?label=version&color=blue)](https://github.com/linnykoleh/claude-code-statusline/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)
![macOS | Linux](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)
![Zero dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)

![claude-code-statusline in a terminal: model, effort, branch and session time; context and usage limit bars; what the session does, the prompt it works on, running, failed and finished tools; how many subagents run and of which types; the current todo; lines changed, commits, the pull request and tokens; the project over all its sessions; usage today, over 30 days and 6 months; commits this week; the burn rate; under it, the running agents with their token graph, context, cost and time](demo/statusline.png)

*Made-up data. Lines with nothing to show are left out, and every line can be turned off.*

```bash
curl -fsSL https://raw.githubusercontent.com/linnykoleh/claude-code-statusline/main/install.sh | bash
```

## Why this one

- **What a prompt costs.** `◐ #12 1m 14s · $0.42`: the prompt Claude works on, for how long, and its dollars so far.
  While Claude waits for you it shows how long the prompt cache stays warm, and how many tokens the next prompt writes
  again once it has gone cold. [What a prompt costs](#what-a-prompt-costs) shows where the money goes.
- **Your usage limits from the first second.** Bars for the context and the 5-hour and weekly limits, with when they
  reset, in every session, before its first request too.
- **This project and all of them.** Tokens, cost, sessions and commits of this project over all its sessions; tokens and
  cost of all your projects today, over 30 days and 6 months, and the burn rate in the window of your 5-hour limit.
  The numbers match [ccusage](https://github.com/ryoppippi/ccusage).
- **What Claude does now.** The running tools and subagents, the current todo, failed and refused tool calls, API
  errors, and hooks and MCP servers that failed.
- **Your work.** Lines changed, your commits today in this project and this week in all your repositories, and the
  branch's pull request with its review state.
- **One command to install.** The computer needs only `curl`: the script brings Python and the rest. Plain Python, no
  dependencies; a run takes about 0.08 s.
- **Stays on your machine.** It reads what Claude Code passes it, the transcripts and git. The only network request
  downloads the public price table, once a week, and git runs without the hooks and filters a repository's own config
  names.

What every part means: [Reading the status line](#reading-the-status-line). A sound when Claude is done or needs you:
[see here](#a-sound-when-claude-is-done-or-needs-you).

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

The script prints the version change, for example `Upgraded claude-code-statusline 0.2.0 -> 0.3.0`.
`claude-code-statusline --version` shows the version you have. Claude Code keeps using the same command, so there is
nothing to set up again, with one exception:

**0.2.0 renames the command** from `cc-statusline` to `claude-code-statusline`. Re-running the installer, or
`claude-code-statusline install` after `uv tool upgrade --reinstall claude-code-statusline-cli`, moves Claude Code's
status line to the new name and keeps the status line you had before for `uninstall`; until then Claude Code runs a
command that is gone. Your settings and cache move to the new name by themselves, to `~/.config/claude-code-statusline`
and `~/.cache/claude-code-statusline`. The environment variables change likewise: `CC_STATUSLINE_CONFIG` is now
`CLAUDE_CODE_STATUSLINE_CONFIG` and `CC_STATUSLINE_OFFLINE` is `CLAUDE_CODE_STATUSLINE_OFFLINE`.

## Reading the status line

The picture above, line by line. In it, Claude works on the twelfth prompt of a session in `payments-api`:

```
[Opus 5.5 xhigh] │ payments-api git:(PAY-512-refund-retries*) │ Refund retries │ ⏱ 2h 14m │ $12.40
Context █████████░░░░░ 61% │ 5h ████░░░░░░░░░░ 28% (resets in 2h 45m) │ Week █████░░░░░░░░░ 38% (resets in 3d 4h)
◐ #12 1m 14s · $0.42 · out 42 tok/s │ ◐ Edit: refund.py │ ◐ Bash │ ✗ Bash │ ✓ Read ×6 │ ✓ Bash ×5 (1✗)
Agents: ◐ 3 running: Explore ×2, Plan · 2 done │ 1.7M tok · $3.43 │ Explore ×3, Plan ×2
▸ Add the retry limit (2/5)
+97 −37 in 2 files │ 3 commits today │ PR #128 approved │ Tokens 1.9M (in 12k · out 210k · cache 1.7M)

Project payments-api ──────────────────────────────────────────────────────────────────────
  987M tok · $1.3k · 61 sessions · 1h 48m with Claude · 5 commits · since 11 Jun
All projects ──────────────────────────────────────────────────────────────────────────────
  Today 21M tok · $36 (1.5× avg)  │  Last 30 days 516M tok · $723  │  Last 6 months 3B tok · $4.2k
  This week: 9 commits · 3 repos · $59
  Burn $11/h → ~$59 by 13:00

⏺ main
◯ ◐ Explore  Reading refund.py for the retry loop                     ▂▃▅▇█▆▄▅ · ctx 31% · $0.42 · 1m 12s · ↓ 62k
◯ ◐ Explore  Grepping the refund handlers                                ▁▂▂▄▃▅▆▄ · ctx 24% · $0.31 · 58s · ↓ 48k
◯ ◐ Plan  Weighing a cap of three retries                             ▄▅▆▅▃▄▅▆ · ctx 57% · $0.66 · 2m 5s · ↓ 114k
```

It has three parts. The first six lines are about **this session**. Under a blank row, `Project payments-api` sums up
**all sessions in this project**, and `All projects` sums up **all your sessions in every project**. An item shows only
when it has something to say, and `lines` in the [settings](#settings) turns whole lines off: each heading below gives
the name of the line in brackets. Under the status line, Claude Code lists the agents that run, from `main` down; the
[agent rows mod](#agent-rows) adds what each one costs and how it moves.

### This session

**The session** (`session`): `[Opus 5.5 xhigh] │ payments-api git:(PAY-512-refund-retries*) │ Refund retries │ ⏱ 2h 14m │ $12.40`

| Part | Means |
|---|---|
| `[Opus 5.5 xhigh]` | the model and its effort level. `max·turn`, in yellow: a skill or ultrathink raised the effort for this prompt. `fast`: fast mode is on. `no think`: thinking is off |
| `payments-api` | the project: the folder the session runs in |
| `git:(PAY-512-refund-retries*)` | the git branch. `*`: there are changes not committed yet. The issue key, `PAY-512`, is a link to your tracker when `issue_url` is set |
| `Refund retries` | the session's name: the one you gave it with `/rename`, else the one Claude made up |
| `⏱ 2h 14m` | how long the session has been open |
| `$12.40` | what the whole session has cost so far, at API list prices (see [Colours, cost and commits](#colours-cost-and-commits)) |

**Context and usage limits** (`context`): `Context █████████░░░░░ 61% │ 5h ████░░░░░░░░░░ 28% (resets in 2h 45m) │ Week …`

| Part | Means |
|---|---|
| `Context █████████░░░░░ 61%` | how full the context window is: green below 50 %, yellow up to 80 %, red from 80 %. Since Claude Code 2.1.336 the share is of the room before Claude Code compacts the conversation, or of the whole window when auto-compact is off. 0 % until the first request |
| `5h ████░░░░░░░░░░ 28% (resets in 2h 45m)` | how much of your 5-hour usage limit is used, and when the window resets. Blue, yellow from 70 %, red from 90 %. Pro and Max plans only |
| `Week █████░░░░░░░░░ 38% (resets in 3d 4h)` | the same for the weekly limit |

**What Claude does now** (`tools`): `◐ #12 1m 14s · $0.42 · out 42 tok/s │ ◐ Edit: refund.py │ ✗ Bash │ ✓ Read ×6`

| Part | Means |
|---|---|
| `◐ #12 1m 14s · $0.42 · out 42 tok/s` | the session's state and the prompt it is about. The mark, as in [Claude Code Sessions](https://github.com/linnykoleh/claude-code-sessions): **◐ green, turning**: Claude is working. **◉ pink**, with `needs you`: Claude waits for your answer (a permission prompt, a question). **○ blue**: Claude is done and waits for your next prompt. `#12`: your twelfth prompt in this session. `1m 14s`: how long Claude has worked on it so far, and once it is done, how long it took. `$0.42`: what this prompt has cost (see [What a prompt costs](#what-a-prompt-costs)). `out 42 tok/s`: how fast Claude wrote its last answer to this prompt, in tokens per second |
| `idle 3m · cache 2m` | while Claude waits for you: since when, and how long the prompt cache stays warm. `cache cold, next prompt +450k tok`: the cache has expired, so your next prompt writes the whole conversation to it again, which costs more |
| `skill tdd` | the skill at work in this prompt |
| `◐ Edit: refund.py` | the tools running now (at most two) and what they work on: a file, a pattern, a host. A shell command is not shown, only `Bash` |
| `✗ Bash` | the last tool call that failed in this prompt |
| `⊘ 1 auto-blocked` | tool calls refused in this prompt: `auto-blocked` by the auto mode's classifier, `rejected` by you, `blocked by rule` by a permission rule |
| `⚠ API 429 ×2 · hook ✗ Stop · MCP ✗ jira` | other trouble in this prompt: API errors (429 is a rate limit), hooks that failed, MCP servers that dropped |
| `✓ Read ×6`, `✓ Bash ×12 (2✗)` | the four tools the session used most, how many times, and how many of those calls failed |

`✗`, `⊘` and `⚠` stay until your next prompt. When the line is wider than the terminal, the parts at its end are left
out, so the tool counts go first.

**Subagents** (`agents`): `Agents: ◐ 3 running: Explore ×2, Plan · 2 done │ 1.7M tok · $3.43 │ Explore ×3, Plan ×2`

| Part | Means |
|---|---|
| `◐ 3 running: Explore ×2, Plan` | how many subagents run now, and of which types. The yellow mark turns while they run, also when the session itself waits; with the [agent rows mod](#agent-rows) each running agent under the prompt turns its own. Claude Code lists each of them there, with what it does and for how long, so the line does not repeat that |
| `2 done` | how many subagents have finished |
| `1.7M tok · $3.43` | the tokens they all used and what they cost |
| `Explore ×3, Plan ×2` | the session's subagents by type. When the line is too wide, the last types go first: `Explore ×3 +1` |

A subagent runs until Claude Code marks it finished, or until a workflow's journal says it ended. Otherwise its
transcript tells: one that wrote in the last minute runs, and so, for up to 15 minutes, does one that waits for the
API's answer or for a tool's result, such as a long test run.

**Todos** (`todos`): `▸ Add the retry limit (2/5)`: the todo Claude is working on, and how many of the list are done.
`✓ All done` when the list is finished.

**Work** (`work`): `+97 −37 in 2 files │ 3 commits today │ PR #128 approved │ Tokens 1.9M (in 12k · out 210k · cache 1.7M)`

| Part | Means |
|---|---|
| `+97 −37 in 2 files` | the lines Claude and its subagents added and removed in this session, and in how many files: only files in the project's repository that git does not ignore, not what they write elsewhere for their own work, such as scripts in a scratchpad |
| `3 commits today` | your commits today in this project's repository, in all its sessions, not only in this one; left out when the project is not a git repository |
| `PR #128 approved` | the branch's pull request (`MR !56` for a GitLab merge request) and its review state: approved green, changes requested red, pending and draft dim. A link to it |
| `Tokens 1.9M (in 12k · out 210k · cache 1.7M)` | the tokens this session used: input, output, and the prompt cache (written and read) |

### This project

**Project** (`project`): `Project payments-api ───` and under it
`987M tok · $1.3k · 61 sessions · 1h 48m with Claude · 5 commits · since 11 Jun`

| Part | Means |
|---|---|
| `987M tok · $1.3k` | the tokens and cost of all sessions in this project, their subagents included |
| `61 sessions` | how many Claude Code sessions ran in this project |
| `1h 48m with Claude` | how long Claude worked on your prompts here, added up over the sessions; sessions that ran at the same time add up too |
| `5 commits` | your commits in the project's repository since that day |
| `since 11 Jun` | the day the oldest transcript of the project is from. Claude Code deletes older transcripts (see [Troubleshooting](#troubleshooting)) |

Shown for the projects you worked in during the last 30 days. It is counted in the background, at most every 5 minutes.

### All your projects

**All projects** (`all_projects` for the whole section; `usage`, `week`, `burn` for its lines): `All projects ───` and
the lines under it count all your sessions in every project.

| Part | Means |
|---|---|
| `Today 21M tok · $36 (1.5× avg)` | the tokens and cost of all sessions today, and how today compares with your average day over the last 30 days |
| `Last 30 days 516M tok · $723`, `Last 6 months 3B tok · $4.2k` | the same over the last 30 days and the last 6 months |
| `This week: 9 commits · 3 repos · $59` | your commits since Monday, in how many repositories, and the cost since Monday |
| `Burn $11/h → ~$59 by 13:00` | the cost per hour in the current window of your 5-hour limit, the one the `5h` bar counts, and where it will end up when that window resets at 13:00. Without a Pro or Max plan there is no limit, and the window is guessed as `ccusage blocks --active` guesses it, from the full hour |

### Agent rows

Since 1.0.0 the mod in [`mod/`](mod), `statusline`, is the whole status line in TypeScript: five rows under the prompt
(model and branch; context and usage limits as pills; the prompt and its tools; lines changed, commits, cache, agents
and skills; the burn rate), and `Project` and `Totals` buttons above the prompt that open this project's totals and
those of today, this week, 30 days and 6 months. It replaces the Python command: install the mod and run
`claude-code-statusline uninstall`. This README still describes the Python command; it is being rewritten for the mod.

Claude Code lists each running agent under the prompt, with its type, what it does, how long it has run and its
tokens. The mod redraws those rows with more of what an agent does:

`◯ ◐ Explore  Reading refund.py for the retry loop      ▂▃▅▇█▆▄▅ · ctx 31% · $0.42 · 1m 12s · ↓ 62k`

| Part | Means |
|---|---|
| `◯ ◐` | Claude Code's own mark of the row, then the mod's, yellow and turning while the agent runs; a row of an agent that does not run has none |
| `Explore  Reading refund.py for the retry loop` | the agent's type, and what it does now as Claude Code sums it up |
| `▂▃▅▇█▆▄▅` | how its tokens grew, a reading every 5 seconds, the last 8: a flat line is an agent that waits for a tool or has stopped |
| `ctx 31%` | how full its context is: yellow from 50 %, red from 80 % |
| `$0.42` | what the agent has cost |
| `1m 12s` | how long it has run; a finished agent keeps the time it ended at |
| `↓ 62k` | its tokens, as Claude Code counts them |

On a narrow terminal the summary is cut first, then the graph, the tokens, the context and the cost go, and the time
stays. Install it from a clone, for all your sessions:

```bash
claude plugin install statusline --marketplace /path/to/claude-code-statusline/mod --scope user
```

Claude Code reads it from that folder, so `/reload-plugins` picks up a `git pull`. To remove it:
`claude plugin uninstall statusline@cc-statusline --scope user && claude plugin marketplace remove cc-statusline`.
Mods use Claude Code's plugin API, which is in early access and may change between releases; where the mod cannot
draw a row (the desktop app, VS Code, the mobile apps), Claude Code's own row stays.

### What a prompt costs

The dollars next to a prompt (`○ #19 1m 38s · $1.19`) are what that prompt cost: the session's cost now, less its cost
before you sent the prompt. Most of it is rarely Claude's answer itself. Each time Claude takes a step with a tool, it
calls the API again and sends the whole conversation with it. One real prompt of 1 minute 38 seconds:

| What | Tokens | Cost |
|---|---|---|
| Reading the conversation from the prompt cache: 11 calls of about 432k tokens each | 4,752,012 | $0.95 |
| Claude's own answer (output) | 6,996 | $0.14 |
| Writing to the prompt cache | 12,548 | $0.10 |

So the longer a session, the more each prompt costs: start a new session or `/clear` for a new task. After a pause the
cache goes cold (`cache cold, next prompt +450k tok`), and the next prompt writes the whole conversation to the cache
again.

The whole story, with what the prompt cache saves and what I do differently since:
[Where the money goes in a Claude Code prompt](https://medium.com/@linnyk.oleh/where-the-money-goes-in-a-claude-code-prompt-70128b50eb1b) on Medium.

### Colours, cost and commits

Numbers are as dim as their labels, but for the session's time and cost on the first line and the titles of the
project and all projects, which are in your terminal's own colour. Colour marks what to look at: the model and its
effort cyan, what the session does green, pink or blue, running tools and agents yellow, lines added green and removed
red, a failed call's `✗` red, a cache about to go cold or cold yellow, and the context and usage limit bars and their
percentages by how full they are.

**Cost** is what the tokens would cost at Anthropic API list prices. On a Pro or Max subscription you do not pay this; read it as a measure of how much work Claude did. Prices come from [LiteLLM's public price table](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json), the source [ccusage](https://github.com/ryoppippi/ccusage) uses, and the numbers match `ccusage daily`. The burn rate matches `ccusage blocks --active` only without a Pro or Max plan: ccusage starts its 5-hour blocks at a full hour, while Claude's limit starts its window at your first request, so the two can end up to an hour apart.

**Commits** are counted in every git repo where you ran Claude Code in the last 30 days, with each repo's `user.email` as the author. Add folders with `repo_dirs` to count other repos too.

## Settings

Optional, in `~/.config/claude-code-statusline/config.json`:

```json
{
  "issue_url": "https://tracker.example.com/browse/{key}",
  "repo_dirs": ["~/code", "~/work"],
  "lines": { "session": true, "context": true, "tools": true, "agents": true, "todos": true,
             "work": true, "project": true, "all_projects": true, "usage": true, "week": true, "burn": false }
}
```

| Key | Meaning |
|---|---|
| `issue_url` | link for the issue key; `{key}` is replaced with it. Without it the key is plain text |
| `repo_dirs` | also count commits in every repo under these folders (up to 3 levels deep) |
| `lines` | turn lines off; all are on unless set to `false`. `project` hides the project's section, `all_projects` the whole section of all projects, `usage`, `week` and `burn` single lines of it |
| `base_command` | another status line command whose output goes above ours; not set unless you set it (0.1.0 kept the status line you had here and showed it above; the next install moves it to `previous_command`) |
| `previous_command` | the status line you had before `claude-code-statusline install`; `claude-code-statusline uninstall` puts it back |
| `refresh_interval_added` | set by `claude-code-statusline install` when it added `refreshInterval: 1` to the status line, so that Claude Code runs it every second, the least it allows: the working mark turns a quarter at each run, and what is counted in the background shows without a new prompt. A run takes about 0.08 s. An upgrade moves the 10 or 2 seconds that earlier versions added to 1; `uninstall` takes the interval out again only when this is set, and an interval you set yourself is never changed |

Environment variables: `CLAUDE_CONFIG_DIR` (default `~/.claude`), `XDG_CACHE_HOME` (cache, default `~/.cache`), `CLAUDE_CODE_STATUSLINE_CONFIG` (settings file), `CLAUDE_CODE_STATUSLINE_OFFLINE=1` (never download prices).

## A sound when Claude is done or needs you

The status line only shows what happens; it plays no sound. Claude Code can, with its own
[hooks](https://docs.anthropic.com/en/docs/claude-code/hooks): a command it runs at the moment something happens. Two
are worth a sound: `Stop`, when Claude has finished its answer, and `Notification` with `permission_prompt`, when it
waits for you to allow a tool. Add them to `~/.claude/settings.json`, next to any `hooks` you have there already.

On macOS, with the system's own sounds (others to choose from are in `/System/Library/Sounds`):

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [{ "type": "command", "command": "afplay /System/Library/Sounds/Blow.aiff >/dev/null 2>&1 &" }] }
    ],
    "Notification": [
      { "matcher": "permission_prompt",
        "hooks": [{ "type": "command", "command": "afplay /System/Library/Sounds/Glass.aiff >/dev/null 2>&1 &" }] }
    ]
  }
}
```

On Linux, with the freedesktop sound theme and PulseAudio or PipeWire (`paplay`):

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [{ "type": "command",
                    "command": "paplay /usr/share/sounds/freedesktop/stereo/complete.oga >/dev/null 2>&1 &" }] }
    ],
    "Notification": [
      { "matcher": "permission_prompt",
        "hooks": [{ "type": "command",
                    "command": "paplay /usr/share/sounds/freedesktop/stereo/dialog-information.oga >/dev/null 2>&1 &" }] }
    ]
  }
}
```

The `&` at the end lets Claude Code go on without waiting for the sound to finish. The sound plays in every open
session, so two sessions finishing at once play it twice. Claude Code can also tell you when it has waited for your
next prompt for a minute (`idle_prompt`) or when an MCP server asks you something (`elicitation_dialog`): add a
`Notification` entry with that matcher for a sound on those too.

## How it works

- Claude Code runs `claude-code-statusline` on every status line update and passes the session as JSON on stdin: the model, the folder, the session's cost and time, how full the context is, and the usage limits.
- Claude Code learns the usage limits from the API's answers, so a new session has none before its first request. The limits are your account's, the same in every session: the cache keeps the newest numbers any session has seen, and every session shows those, from its first second. A window that has reset since shows 0 %. Before Claude Code sends the first request, the context shows 0 % too.
- The session's tools, todos, name, tokens, output speed and changed files come from its transcript, `~/.claude/projects/<project>/<session>.jsonl`. Each update reads only what was added since the previous one; the first update of a long session reads it in the background. Each response counts once, though Claude Code logs it in several records.
- The branch and the `*` come from a `git status` that takes no locks, so it does not get in the way of your own git commands. Programs that a repository's own config names are not run: no fsmonitor hook, filter or gpg, and with git 2.45 or later no fetch either. A `.git` that came with a download cannot get them run by the status line looking at the folder.
- Usage over days and months comes from all transcripts (sessions and their subagents). They are read in the background at most every 5 minutes, and every minute when your 5-hour window has just renewed and has no burn rate yet; only files that changed are read again. The agents line refreshes every 5 seconds. Rendering reads the cached numbers, so it stays fast.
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

## See also

[Claude Code Sessions](https://github.com/linnykoleh/claude-code-sessions): browse, search and resume all your
Claude Code sessions across every project in the terminal, with what each one cost.

## Development

```bash
mise install          # uv
mise run test         # or: uv run --group dev pytest -q
echo '{}' | uv run claude-code-statusline
uv run python demo/make_demo.py   # redraw demo/statusline.png on made-up data (needs Google Chrome or Chromium)
claude plugin validate mod && claude plugin test mod   # the agent rows mod
```

Bump `__version__` in `src/claude_code_statusline/__init__.py` with each release: the installer then prints the version
change, and `uv tool upgrade` picks it up without `--reinstall`.

Code in `src/claude_code_statusline/`: `usage.py` reads transcripts, `stats.py` sums them up, `session.py` follows the current session, `agents.py` its subagents, `render.py` the text and colours, `cli.py` rendering, background refreshes and install. The agent rows mod is `mod/hooks/register.ts`. The
demo draws its rows by hand, as the mod runs only inside Claude Code: keep `AGENT_ROWS` in `demo/make_demo.py` in step
with it.
