# claude-code-statusline

**The [Claude Code](https://docs.anthropic.com/en/docs/claude-code) status line as a mod: what every prompt costs,
and why.** The context and the 5-hour and weekly usage limits, the prompt at work and its cost, the lines changed,
commits, agents and skills, the burn rate, the session's tokens and the prompt cache, in five rows under the prompt;
panels with this project's totals, those of today, this week, 30 days and 6 months, the session's agents, and its todo
list, tools and skills.

[![Version](https://img.shields.io/github/v/release/linnykoleh/claude-code-statusline?label=version&color=blue)](https://github.com/linnykoleh/claude-code-statusline/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Claude Code mod](https://img.shields.io/badge/Claude%20Code-mod-d77757)
![TypeScript](https://img.shields.io/badge/TypeScript-3178c6)

![The status line in a terminal, animated: a prompt is sent and three agents start under it one by one, their token graphs, context, cost and time growing, one of them ending; above the prompt the Project, Totals, Agents and Session panels open in turn; under it the model, project, branch, session time and cost; pills for the context and the 5-hour and weekly limits; the prompt with its time, cost, tools and the burn rate; lines changed, commits, pills for the agents and skills; the session's tokens, in, out and cache, and a pill for the prompt cache](demo/statusline.gif)

*Made-up data.*

```
/plugin install statusline --marketplace linnykoleh/claude-code-statusline
```

## Contents

- [Install](#install) · [Update](#update) · [From the Python command (0.x)](#from-the-python-command-0x)
- [Reading the status line](#reading-the-status-line): the five rows, the panels, the agent rows, colours
- [Settings](#settings) · [Commands](#commands) · [How it works](#how-it-works)
- [Uninstall](#uninstall) · [Troubleshooting](#troubleshooting) · [Development](#development) ·
  [Changelog](CHANGELOG.md)

## Install

At the prompt of a Claude Code session in a terminal:

```
/plugin install statusline --marketplace linnykoleh/claude-code-statusline
```

Answer `y` to add the marketplace, then pick the user scope. The status line is there at once, in this session and
in every session after. From a shell instead:

```bash
claude plugin install statusline --marketplace linnykoleh/claude-code-statusline
```

### Requirements

- **Claude Code 2.1.341 or later**, in a terminal. This is a mod: it draws through Claude Code's plugin API, which is
  in early access and may change between releases.
- **A [Nerd Font](https://www.nerdfonts.com/) in the terminal** (MesloLGS NF, JetBrainsMono Nerd Font, …) for the
  pills' round ends and icons. Without one they show as boxes.
- **git** for the branch, the lines changed and the commits; **curl** for the price table. Each is optional: what it
  gives is left out without it.

The mod draws the whole status line. A `statusLine` command in your settings is hidden under it and still runs:
remove it to save that.

## Update

```bash
claude plugin marketplace update claude-code-statusline
claude plugin update statusline@claude-code-statusline
```

Then `/reload-plugins` in a session that is open, or start a new one. To have Claude Code update it by itself: in a
session, `/plugin`, open **Marketplaces**, pick `claude-code-statusline` and turn on auto-update.

### From the Python command (0.x)

Versions before 1.0.0 were a Python command named `claude-code-statusline`. Take it out, then install the mod:

```bash
claude-code-statusline uninstall               # puts back the status line you had before, removes its cache
uv tool uninstall claude-code-statusline-cli   # or: pipx uninstall claude-code-statusline-cli
```

The agent rows mod of 0.4 is part of this one; remove it with
`claude plugin uninstall agent-rows@cc-statusline && claude plugin marketplace remove cc-statusline`. The `issue_url`
setting is now the mod's **Issue link** option: see [Settings](#settings).

## Reading the status line

The picture above, row by row. Claude works on the twelfth prompt of a session in `payments-api`:

```
Opus 5.5 xhigh    payments-api    ⎇ PAY-512-refund-retries*    Refund retries                    (⏱ 2h 14m · $12.40)
(  █████░░░ 61%)  (5h ██░░░░░░ 28% · 2h 45m)  (7d ███░░░░░ 38% · 3d 4h)
◐ #12 1m 14s · $0.42 · 42 tok/s    ✗ Bash    Burn $11/h → $56 by 17:05
+97 −37 in 2 files · 3 commits today    (🤖 5 · $3.43)
Tokens 1.9M (in 12k · out 210k · cache 1.7M)    (  cache 59m left)
```

What has not happened yet shows as zero, such as `🤖 0 · $0.00` before the first agent. A narrow terminal halves
the gaps between the parts, then drops the parts at the end of a row first, keeping what matters most (the time and cost
of row 1, the burn rate of row 3); a short window drops rows from the bottom.

### The five rows

**1. The session.** The model and its effort (`max·turn` in yellow when a skill or ultrathink raised it for the turn,
`fast` in fast mode); the project; the branch, with `*` when it has changes and its issue key a link when the [Issue
link](#settings) is set; the session's name, yours from `/rename` or the one Claude gave it, up to 42 columns and cut
shorter when the row has less room. At the right edge, in a grey pill, how long the session has run and what it has
cost.

**2. Context and limits**, as pills. How full the context window is: a sun, a cloud from 50 % (amber), a storm from 80
% (red). The 5-hour and weekly usage limits, blue, amber from 70 % and red from 90 %, with when each resets. A bar has
10 cells of 10 %; the cell after the full ones is shaded by quarters in the bar's colour (`░ ▒ ▓`, 2.5 % each), so 1 %
shows as a light quarter, not a whole cell.

**3. The prompt.** The mark says what the session does: green and turning while Claude works, `◉ needs you` while a
permission prompt or a question waits for you, `○` while it waits for your next prompt. Then the prompt's number, how
long it has taken, what it has cost so far and how fast the last answer was written. Then the last call that
failed (`✗`) and the calls that were refused (`⊘`). Last, the burn rate: what the current 5-hour window costs
an hour, and where it ends up when the window resets. The tools at work and what else went wrong (API errors, failing
hooks, MCP servers that dropped) are in the Session panel.

**4. The work.** `+97 −37 in 2 files`: the lines Claude and its agents changed in the project's repository, in files
git does not ignore; what they write elsewhere for their own work, such as scripts in a scratchpad, does not count. The
changes a shell command makes (`sed -i`, `cat > file`, a script) count as edits do, except where git itself moves the
tree: a pull, a switch of branches, a stash. Claude Code logs the lines of only the first five files a command changes, so
after a command that changes more, all the files are counted but not all the lines. Then your commits today in this
repository. Then the pills: the agents of the session, a workflow's among them, and what they cost (purple while one
runs), and the skills it used and what the work under them cost (a book), each with zeros before the first; the Agents
and Session panels above the prompt name them. Claude's todo list is in the Session panel.

**5. The tokens and the cache.** The tokens the session used, without its agents': `in`, the input that did not go
through the prompt cache, `out`, what Claude wrote, and `cache`, what was written to the cache and read from it, in the
colour of the prompt cache's pill. Then `cache 59m left`: how long the prompt cache stays warm. A prompt sent before
then reads the conversation from the cache, which costs a tenth of the input price; after it, the next prompt writes the
whole conversation to the cache again, which costs more and counts more against the limits. The pill is amber in its
last minute; once cold it reads `cache cold · +180k tok`, how many tokens the next prompt writes again; before the
session's first answer, `no cache yet`.

### Project, Totals, Agents and Session

Four buttons above the prompt open a panel each, one at a time; click the open one again to close it. Without a
mouse: `ctrl+x tab` to the band, then Enter.

| Panel | Shows |
|---|---|
| **Project** | this project over all its sessions: since when its transcripts go back · cost and tokens · sessions and the cost of one · time with Claude and per session · your commits, today among them |
| **Totals** | all your projects: the session · today, and how it compares with your average day · this week · the last 30 days · the last 6 months, each with its cost and tokens |
| **Agents** | the session's agents, those that ended too: how many, how many run and what they all cost; then a line each, the running first, then the newest: its type and what it does, how its tokens grew, its context, cost, time and tokens. A workflow is a line too: its name, the phase it is in (`phase 1 of 3 Critics`), how many of the agents it started are done and what they all cost; while it runs, its agents are under it, each with the tool it runs now and what for (`critic:runtime  Bash · Run the test suite`). Up to 10 lines (fewer in a short window), then `+N more` |
| **Session** | what Claude means to do, does and did: its todo list, a line each (`✓` done, `▸` at work, `·` waiting); the tools at work, with the file or pattern they work on (`now  ◐ Edit refund.py · ◐ Bash ×2`); what went wrong in the session (`alarms  API 529 ×2 · hook ✗ Stop ×3 · MCP ✗ jira`); every tool it used, from the most used, with how many of its calls failed (`Bash ×7 (1✗)`), the Skill tool left out as the next line names what it loaded; then the skills it used, by their full names, with what the work under each cost (`superpowers:brainstorming · $1.12`; no sum where no answer is marked with the skill), each a pink pill like the book pill under the prompt that counts them. A skill's cost is that of the answers Claude Code marks as written under it, at API prices: part of the session's cost, not on top of it; what an agent does under a skill is in the agents' cost |

### Agent rows

Claude Code lists the running agents under the prompt. The mod redraws each row with more of what the agent does:

```
◯ ◐ Explore  Reading refund.py for the retry loop            ▂▃▅▇█▆▄▅ · ctx 31% · $0.42 · 1m 12s · ↓ 62k
```

| Part | Means |
|---|---|
| `◐` | yellow and turning while the agent runs; a row of an agent that does not run has none |
| `Explore  Reading refund.py …` | its type, and what it does now as Claude Code sums it up |
| `▂▃▅▇█▆▄▅` | how its tokens grew, a reading every 5 seconds: a flat line is an agent waiting for a tool, or stopped |
| `ctx 31%` | how full its context is: yellow from 50 %, red from 80 % |
| `$0.42` · `1m 12s` · `↓ 62k` | what it cost, how long it has run (a finished one keeps its time), its tokens |

On a narrow terminal the label is cut first, then the graph, the tokens, the context and the cost go; the time stays.

### Colours

The colours are Claude Code's own theme's, so the line follows your theme, light or dark. Numbers are as dim as their
labels; colour is for state: what runs, what failed, what fills up.

## Settings

One option, **Issue link**: your tracker's URL with `{key}` where the issue key goes, such as
`https://example.atlassian.net/browse/{key}`. With it, the key in a branch name like `PAY-512-refund-retries` is a
link. Set it in `/config` (the row `statusline.issueUrl`), or from a shell:

```bash
echo '{"issueUrl":"https://example.atlassian.net/browse/{key}"}' | claude plugin configure statusline@claude-code-statusline --values-stdin
```

## Commands

| Command | Does |
|---|---|
| `/totals` | prints the five rows and the totals of today, this week, 30 days, 6 months and this project in the transcript, where you can copy them |

## How it works

- **From Claude Code:** the model, the folder, the context window, the usage limits, the session's cost, the prompt
  cache, the agents with their cost, and whether the session works or waits.
- **From the transcripts** in `~/.claude/projects`: the prompt, the tools, the todos, the session's name and the lines
  changed, read from where the previous read stopped. Also the agents Claude Code does not list: a workflow's, and those
  from before the mod was loaded. An agent has one id in both places; where Claude Code lists it, its entry is taken.
  The cost of the others is counted from their tokens at API prices. All sessions are summed up in the background every five
  minutes and cached per file in `~/.cache/claude-code-statusline-mod`; the first count reads your whole history and
  can take a minute, and the totals show once it is done. Costs are counted as
  [ccusage](https://github.com/ryoppippi/ccusage) counts them.
- **From git**, run with the programs a repository's own config can name turned off (an fsmonitor, filters, gpg, a
  bare repository planted in a download).
- **Prices** come from [LiteLLM's public price table](https://github.com/BerriAI/litellm), the one ccusage uses,
  downloaded with curl once a week. Costs are what the tokens would cost on the API: an estimate, not your bill.

Nothing else leaves your machine.

## Uninstall

```bash
claude plugin uninstall statusline@claude-code-statusline
claude plugin marketplace remove claude-code-statusline
rm -rf ~/.cache/claude-code-statusline-mod
```

## Troubleshooting

- **Boxes instead of the pills' round ends and icons:** the terminal's font is not a Nerd Font.
- **The panels say `still counting`:** the first count of your history has not finished yet.
- **A change does not show:** run `/reload-plugins`, or start a new session.
- **Nothing is drawn:** mods need Claude Code 2.1.341 or later in a terminal. `claude --debug` logs a hook that was
  skipped, with why.

## Development

```
.claude-plugin/   plugin.json (the mod and its option), marketplace.json, icon.png
hooks/            the hooks module
  register.tsx      the hooks, and the timers that keep the numbers fresh
  rows.tsx          the five rows
  panel.tsx         the Project, Totals, Agents and Session panels
  agent-row.ts      the agent rows under the prompt
  sources.ts        reading transcripts, git and the price table through Claude Code
  transcript.ts     what a session does, from its transcript
  totals.ts         the totals of all sessions
  format.ts         numbers, times and outside text
types/            what the mod keeps in Claude Code's state
tests/            the tests, run in Claude Code's test kit
demo/             make-demo.ts draws the README's GIF, the social preview and the icon from made-up data
```

Run the mod from a clone with `claude --plugin-dir .`: Claude Code reloads it as you save, and lays the API's types
in `.claude-plugin/types/` for your editor. With [mise](https://mise.jdx.dev/):

```bash
mise run test        # claude plugin test .
mise run validate    # claude plugin validate .
mise run typecheck   # tsc against the API's types
mise run demo        # the GIF and pictures; needs Chrome, ffmpeg and MesloLGS NF
```

To change something: fork, make a branch, keep `mise run test`, `validate` and `typecheck` green, run `mise run demo`
when what is drawn changes, and open a pull request that says what it changes on screen. Each release raises the
`version` in `.claude-plugin/plugin.json` and gets a `vX.Y.Z` tag and an entry in the [changelog](CHANGELOG.md).

## License

[MIT](LICENSE)
